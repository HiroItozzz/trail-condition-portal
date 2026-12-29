import asyncio
import logging
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from trail_status.models import DataSource
from trail_status.services.db_writer import DbWriter
from trail_status.services.email_notifier import EmailNotifier
from trail_status.services.llm_client import ConversationalAi, DeepseekClient, GeminiClient, GptClient, LlmConfig
from trail_status.services.pipeline import AiPipeline, UpdatedDataList
from trail_status.services.prompt_utils import PromptFile
from trail_status.services.slack_notifier import SlackNotifier
from trail_status.services.types import ConditionSchemaAiList, ResultSingle, SourceSchemaSingle

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "登山道状況の自動スクレイピング・AI解析・DB同期パイプライン"

    def add_arguments(self, parser):
        parser.add_argument("--source", type=str, help="処理対象の情報源ID（指定しなければ全ての情報源を処理）")
        parser.add_argument(
            "--model",
            type=str,
            choices=[
                "deepseek-reasoner",
                "deepseek-chat",
                "gemini-3-flash-preview",
                "gemini-flash-latest",
                "gemini-3.1-flash-lite-preview",
                "gemini-2.5-flash",
                "gpt-5-mini",
                "gpt-5-nano",
            ],
            help="使用するAIモデル（指定しなければプロンプトファイル設定またはデフォルトを使用）",
        )
        parser.add_argument("--dry-run", action="store_true", help="実際にDBに保存せず、処理結果のみ表示")
        parser.add_argument("--new-hash", action="store_true", help="既存のハッシュを無視しLlm処理実行")

    def handle(self, *args, **options):
        source_id = options.get("source")
        ai_model = options.get("model")
        dry_run = options["dry_run"]
        new_hash_mode = options["new_hash"]

        logger.info(
            f"trail_sync コマンド開始 - source_id: {source_id}, model: {ai_model}, dry_run: {dry_run}, new_hash: {new_hash_mode}"
        )

        # ───────── Step1 基本コマンドライン引数の処理 ─────────
        if new_hash_mode:
            self.stdout.write(
                self.style.WARNING("NEW-HASHモード: 更新のないサイトデータも変更されます。本当に実行しますか？")
            )
            choice = input("(y/N): ")
            if choice != "y":
                self.stdout.write(self.style.WARNING("実行を中断します。"))
                return

        if dry_run:
            self.stdout.write(self.style.WARNING("DRY-RUNモード: DBには保存されません"))

        # ───────── Step2 処理対象の情報源をDBから取得 ─────────
        source_data_list = self.setup_data_source(source_id)
        if source_data_list is None:
            return

        # ───────── Step3 スクレイピング・名寄せ処理を実行（非同期） ─────────
        processor = AiPipeline(
            source_data_list, client_factory=self.default_client_factory, ai_model=ai_model, new_hash_mode=new_hash_mode
        )
        all_source_results: UpdatedDataList = asyncio.run(processor.run())

        # ───────── Step4 DB保存・スラック通知（同期処理） ─────────
        save_failures: dict[int, str] = {}
        if not dry_run:
            for source_data, result_by_source in all_source_results:
                try:
                    self.process_result(source_data, result_by_source, new_hash_mode=new_hash_mode)
                except Exception as e:
                    save_failures[source_data.id] = str(e)
                    # 1情報源の保存失敗で後続の情報源まで止めない
                    logger.exception(f"DB保存処理でエラー発生: {source_data.name}")
                    error_message = f"DB保存処理でエラー発生: {e}"
                    SlackNotifier().send_error_notification(
                        source_name=source_data.name,
                        error_message=error_message,
                    )
                    EmailNotifier().send_error_notification(
                        source_name=source_data.name,
                        error_message=error_message,
                    )

        # ───────── Step5 結果サマリーをコンソールに表示 ─────────
        summary = self.generate_summary(all_source_results, save_failures)
        self.print_summary(summary)

        if save_failures:
            raise CommandError(f"DB保存に失敗した情報源があります: {len(save_failures)}件")

    def setup_data_source(self, source_id: int | None) -> list[SourceSchemaSingle] | None:
        """処理対象の情報源をDBから取得"""
        if source_id:
            try:
                source = DataSource.objects.get(id=source_id)
                if source.data_format != "WEB":
                    logger.error(f"情報源のデータ形式が'WEB'ではありません: {source_id}: {source.data_format}")
                    self.stdout.write(
                        self.style.ERROR(f"情報源のデータ形式が'WEB'ではありません: {source_id}: {source.data_format}")
                    )
                    return
                model_data_single = SourceSchemaSingle(
                    id=source.id,
                    name=source.name,
                    url1=source.url1,
                    prompt_file=PromptFile.load_merged_config(source.prompt_filename, url=source.url1),
                    content_hash=source.content_hash,
                )
                source_data_list = [model_data_single]
                self.stdout.write(f"情報源: {source.name}")
            except DataSource.DoesNotExist:
                logger.error(f"指定された情報源が見つかりません: {source_id}")
                self.stdout.write(self.style.ERROR(f"指定された情報源が見つかりません: {source_id}"))
                return
        else:
            # CLI引数なしの場合、data_format='WEB'のすべての情報源を処理リストに追加
            source_data_list = [
                SourceSchemaSingle(
                    id=s.id,
                    name=s.name,
                    url1=s.url1,
                    prompt_file=PromptFile.load_merged_config(s.prompt_filename, url=s.url1),
                    content_hash=s.content_hash,
                )
                for s in DataSource.web.all()
            ]
            self.stdout.write(f"全ての情報源を処理: {len(source_data_list)}件")
        return source_data_list

    def process_result(
        self, source_data: SourceSchemaSingle, result_by_source: ResultSingle | BaseException, new_hash_mode
    ) -> None:
        """DB保存・通知の処理"""

        match result_by_source:
            case ResultSingle(success=True, content_changed=False | None) if not new_hash_mode:
                DbWriter(source_data, result_by_source).save_to_source()
                self.stdout.write(self.style.WARNING(f"コンテンツ変更なし: {source_data.name} - LLM処理スキップ"))

            case ResultSingle(success=True):
                writer = DbWriter(source_data, result_by_source)
                writer.save_to_source()

                if not result_by_source.content_changed:
                    logger.info("NEW-HASHモード: 既存データと再度照合します")

                db_result = writer.persist_condition_and_usage()

                self.stdout.write(
                    self.style.SUCCESS(
                        f"DB保存完了: {db_result['name']}\n更新: {db_result['updated']}件 - 新規作成: {db_result['created']}件 - 計: {db_result['count']}件 (コスト: ${db_result['cost']:.4f})"
                    )
                )

                # Slack/email通知を送信（ハッシュ更新検知時）
                if db_result["updated"] > 0 or db_result["created"] > 0:
                    slack_client = SlackNotifier()
                    slack_client.send_update_notification(
                        source_name=db_result["name"],
                        updated_count=db_result["updated"],
                        created_count=db_result["created"],
                        total_count=db_result["count"],
                        cost=db_result["cost"],
                    )

                    email_client = EmailNotifier()
                    email_client.send_update_notification(
                        source_name=db_result["name"],
                        updated_count=db_result["updated"],
                        created_count=db_result["created"],
                        total_count=db_result["count"],
                        cost=db_result["cost"],
                    )

            case ResultSingle(message=error_message):
                self._notify_error(source_data, error_message)

            case BaseException() as e:
                self._notify_error(source_data, f"予期せぬエラー: {e}")

    @staticmethod
    def _notify_error(source_data: SourceSchemaSingle, error_message: str) -> None:
        """失敗時のSlack/email通知"""
        SlackNotifier().send_error_notification(
            source_name=source_data.name,
            error_message=error_message,
        )
        EmailNotifier().send_error_notification(
            source_name=source_data.name,
            error_message=error_message,
        )

    @staticmethod
    def default_client_factory(config: LlmConfig) -> ConversationalAi:
        """AI処理のインスタンスのファクトリメソッド"""
        if config.model.startswith("deepseek"):
            ai_client = DeepseekClient(config)
        elif config.model.startswith("gemini"):
            ai_client = GeminiClient(config)
        elif config.model.startswith("gpt"):
            ai_client = GptClient(config)
        else:
            raise ValueError(f"サポートされていないモデル: {config.model}")
        return ai_client

    def generate_summary(self, results: UpdatedDataList, save_failures: dict[int, str] | None = None) -> dict[str, Any]:
        """処理結果のサマリーを生成"""
        summary: dict[str, Any] = {
            "results": [],
            "success_count": 0,
            "error_count": 0,
            "skipped_count": 0,
            "total_conditions": 0,
        }

        for source_data, result in results:
            if save_failures and source_data.id in save_failures:
                summary["results"].append(
                    {
                        "source_name": source_data.name,
                        "status": "error",
                        "message": f"DB保存処理でエラー発生: {save_failures[source_data.id]}",
                    }
                )
                summary["error_count"] += 1
                continue

            match result:
                # コンテンツ変更なしの場合
                case ResultSingle(success=True, content_changed=False | None):
                    summary["results"].append(
                        {
                            "source_name": source_data.name,
                            "status": "skipped",
                            "reason": "コンテンツ変更なし",
                        }
                    )
                    summary["skipped_count"] += 1

                # 正常処理の場合
                case ResultSingle(success=True):
                    conditions_count = self._get_conditions_count(result)
                    summary["results"].append(
                        {
                            "source_name": source_data.name,
                            "status": "success",
                            "conditions_count": conditions_count,
                        }
                    )
                    summary["success_count"] += 1
                    summary["total_conditions"] += conditions_count

                # スクレイピング失敗時
                case ResultSingle(message=message):
                    summary["results"].append(
                        {
                            "source_name": source_data.name,
                            "status": "error",
                            "message": message,
                        }
                    )
                    summary["error_count"] += 1

                # BaseExceptionクラスだった場合
                case BaseException() as e:
                    summary["results"].append(
                        {
                            "source_name": source_data.name,
                            "status": "error",
                            "message": f"予期せぬエラー発生: {e}",
                        }
                    )
                    summary["error_count"] += 1

        return summary

    def _get_conditions_count(self, result: ResultSingle) -> int:
        """結果からレコード数を安全に取得"""
        match result:
            case ResultSingle(
                success=True,
                extracted_trail_conditions=ConditionSchemaAiList(trail_condition_records=records),
            ):
                return len(records)
            case _:
                return 0

    def print_summary(self, summary: dict[str, Any]) -> None:
        """処理結果のサマリーを表示"""
        self.stdout.write("\n" + "=" * 50)
        self.stdout.write("処理結果サマリー")
        self.stdout.write("=" * 50)

        for result in summary["results"]:
            if result["status"] == "error":
                self.stdout.write(self.style.ERROR(f"❌ {result['source_name']}: {result['message']}"))
            elif result["status"] == "skipped":
                self.stdout.write(self.style.WARNING(f"⏭️  {result['source_name']}: {result['reason']}"))
            else:
                self.stdout.write(
                    self.style.SUCCESS(f"✅ {result['source_name']}: {result['conditions_count']}件の状況情報")
                )

        self.stdout.write(
            f"\n成功: {summary['success_count']}件, スキップ: {summary['skipped_count']}件, エラー: {summary['error_count']}件"
        )
        self.stdout.write(f"取得された状況情報の総数: {summary['total_conditions']}件")
