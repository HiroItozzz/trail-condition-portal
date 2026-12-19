# 画面・URL 仕様（2026-12-20）

`config/urls.py`、`trail_status/urls.py`、`trail_status/views.py` から起こした。

## 1. 画面の URL

| URL | 名前 | ビュー | 内容 |
|---|---|---|---|
| `/` | `trail-list` | `TrailListView` | 登山道状況の一覧（トップ） |
| `/trails/<pk>/` | `trail-detail` | `TrailDetailView` | 登山道状況の詳細 |
| `/sources/` | `source-list` | `SourceListView` | 情報源の一覧 |
| `/blogs/` | `blog-list` | `BlogListView` | 巡視ブログの一覧 |
| `/about/` | `about` | テンプレートのみ | このサイトについて |
| `/site-policy/` | `site-policy` | テンプレートのみ | サイトポリシー |
| `/robots.txt` | - | テンプレートのみ | `text/plain` |
| `<DJANGO_ADMIN_PATH>`（既定 `/admin/`） | - | Django 管理サイト | 管理画面 |

`DEBUG=True` のときだけ、`/static/` を開発サーバーが配信する。

### 1.1 一覧 `/`

クエリパラメータ（すべて任意）:

| 名前 | 内容 | 不正な値のとき |
|---|---|---|
| `source` | `DataSource.id`（整数） | 整数でなければ 400（`BadRequest`） |
| `area` | `AreaName` の値（例 `OKUTAMA`） | 検証なし。該当なしで0件表示 |
| `status` | `StatusType` の値（例 `CLOSURE`） | 検証なし。該当なしで0件表示 |

- 対象は `disabled=False` のレコード。`resolved_at` では絞らないので、解消済みのものも出る。
- 並び順は `reported_at` の降順、次に `created_at` の降順。
- 表示する付随情報:
  - 最新の更新日: 全レコードの `synced_at` の最大値
  - 最終巡回日時: WEB 情報源の `last_checked_at` の最大値
  - 直近1週間に更新された情報源: `synced_at` が7日以内のもの。ただし、情報源の登録日から1日以内の更新は「新規追加」とみなして除外する
- サイドバー（全ページ共通）: 山域・状況・情報源のフィルター選択肢（データがある項目だけ）と、直近7日に追加された WEB 情報源（新しい順に5件まで）。

### 1.2 詳細 `/trails/<pk>/`

- 1件を表示し、ヤマレコの検索リンクを組み立てる（山名と山域から。クエリは EUC-JP でエンコード）。

### 1.3 情報源一覧 `/sources/`

- `data_format="WEB"` の情報源を `organization_type`、`id` の順に並べ、機関種別ごとにグループ化して表示する。

### 1.4 巡視ブログ `/blogs/`

- `data_format="BLOG"` の情報源を `area_name`、`id` の順に並べ、山域ごとにグループ化して表示する。山域の並びは `AreaName` の定義順で、山域が空のものは「その他」として末尾。
- 各情報源につき、`disabled=False` の記事を投稿日時の新しい順に最大4件。

## 2. REST API（`api/`）は動いていない

`api/` に、`TrailCondition` の一覧・作成（`trail-conditions/`）と、詳細・更新・削除（`trail-conditions/<int:pk>`）のビューがあるが、現状は**公開されていない**。

- `config/urls.py` に `api.urls` が組み込まれていない
- `INSTALLED_APPS` に `api` と `rest_framework` がない（`rest_framework` はコメントアウト）
- `pyproject.toml` の依存関係に Django REST Framework がない（コード上は `rest_framework` を import しているので、そのままでは動かない）

復活させるなら、依存の追加、`INSTALLED_APPS` への登録、`config/urls.py` への組み込み、ページネーションや権限（コードは「管理者以外は読み取りのみ」）の設定が要る。使う予定がなければ、`api/` ごと削除するほうが誤解がない。
