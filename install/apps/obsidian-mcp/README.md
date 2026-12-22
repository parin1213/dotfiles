# Obsidianをチャットから使う

ラズパイ上のVaultを [Obsidian CLI](https://obsidian.md/help/cli) に近い操作名で扱います。
デスクトップアプリを起動せず、Vault内のMarkdownと画像を扱います。
対象ノートは `path="Notes/例.md"` のようにVaultのルートから指定します。
画面で選択中のノートや同名ファイルから編集先を推測しません。

## ノートの探し方

| ツール | 使い方 |
|---|---|
| `folders` / `files` | `folder` 以下のフォルダ / Markdownを再帰的に列挙。省略時はVault全体 |
| `search` | `query` をパスと本文から部分一致で検索。結果の `id` を `path` として使える |
| `search_context` | 本文の一致行をパス・行番号・抜粋で取得 |
| `outline` / `read` | 見出しの階層と行範囲を確認し、全文、`heading` の節、または `start_line` から `end_line` までを読む。行番号は1始まりで両端を含む |
| `links` / `backlinks` | 内部リンクと行番号 / リンク元ごとの件数を取得。未解決のリンク先は `null` |
| `properties` | ノートのYAMLプロパティを文字列またはその配列で取得。`name="topic", value="engineering"` で絞り込み |
| `tags` | プロパティと本文のタグを取得。`name="til"` で該当ノートを検索 |

一覧は `limit`（1〜50件）で件数を指定し、続きは `next_offset` を `offset` に渡します。
`properties` と `tags` は `path` でノートを指定します。省略するとVault全体または `folder` 内で名前ごとのノート数を返します。
検索は `path` でフォルダまたはファイルを指定でき、`case=true` で大小文字を区別します。
通常のノートと台帳を先に表示し、原文・書籍と健康データの自動取得記録は後に表示します。
食事の確認には `search_context(query="2026-12-20", path="ログ/食事ログ.md")` で日付を探し、必要な行だけを `read` で読みます。

## 画像を扱う

- `files(folder="Attachments", ext="image")` で画像を探します。`ext` を省くとMarkdownだけを返します。拡張子を指定した絞り込みや、`links` からの埋め込み画像の特定もできます。
- `read_attachment(path="Attachments/図.png")` は画像を MCP の `image` として返します。クライアントによって表示できる形式は異なります。
- `create_attachment` は `path` に新しい画像のパスを指定して、ChatGPTの添付ファイル `file` か、画像そのものをBase64で表した `data_base64` を渡します。両方の同時指定やデータURLは扱いません。

例えばチャットに写真を添付し、「この写真を Attachments/机.jpg に保存して、Notes/机.md の末尾に貼って」と依頼します。
保存結果の `embed` が `![[Attachments/机.jpg]]` です。ノート本文への挿入には `read` と `append` を使います。
保存した画像は元のバイト列のままで、撮影情報も残ります。保存先は `Attachments/` 内の既存フォルダです。
同名ファイルの上書きと `Attachments/health/` への書き込みは拒否します。

PNG・JPEG・WebP・GIF は8MiB、100フレーム、合計2500万画素までです。SVG は512KiBまでの静的な図表に限定し、外部参照、スクリプト、処理命令などを拒否します。
ChatGPT の [ファイル入力](https://developers.openai.com/plugins/reference) は `openai/fileParams` を使い、一時ファイルの取得先を `https://files.oaiusercontent.com/` に限定します。別のホストへの転送や任意URLの取得は行いません。

## ノートの書き方

- `create(path, content)` は既存フォルダに新規作成します。同名ファイルがあれば保存を拒否します。
- `append` / `prepend` は `path`、`content`、直前の `read` が返した `version` を指定します。末尾またはプロパティの直後に追記します。`heading` を指定すると節の末尾または見出し直後に追記します。`inline=true` で改行を補いません。
- `replace` は同じノートの1〜20か所をまとめて置換します。各 `old` が元の本文に1回だけ現れ、対象範囲が重ならず、`new` が空でない場合に一度だけ書き込みます。正規表現は使いません。

```json
{
  "path": "Notes/例.md",
  "version": "readの返したversion",
  "changes": [{"old": "状態は未着手", "new": "状態は完了"}]
}
```

読み取り後にノートが変わったら、再取得して変更箇所を確認します。同期と保存は同じロックを使います。
`_raw/`、`_scans/`、`Attachments/health/`、日別の機械記録、健康ダッシュボード、AGENTS.md と CLAUDE.md は汎用ツールの書き込み対象外です。
ファイル削除・移動、任意コマンド実行、プラグイン操作は公開しません。
従来の `fetch(id)` は全文取得、`create_note(path, content)` は新規作成として引き続き使えます。

## MCPから保存した内容の同期

ラズパイの `~/obsidian-vault` では、ノートや画像の保存、`health_record` の新規記録に成功するとGit同期を予約します。
最後の保存から30秒後、または最初の保存から3分後の早い方で同期を開始します。
例えば12時00分00秒に画像、12時00分15秒にノートを保存したら、12時00分45秒にまとめてコミットし、PullしてからPushします。
読み取り、失敗した保存、同じ健康記録の再送では期限を延ばしません。

すぐに反映したい場合は、引数なしの `sync` を呼びます。定期同期と同様にVault全体が対象です。
戻り値の `commits_pushed` は送信したコミット数です。`up_to_date` は送信する変更がなかったことを示します。
同期中に別の同期や保存を要求すると、処理中との応答を返します。保存済みのデータは再送せず、必要なら `sync` だけを再実行します。

予約時刻は `.git/obsidian-mcp-sync.pending` に保持し、MCPの再起動時に復元します。
定期同期は予約期限の前ならその回を見送り、期限後の未処理分や通信失敗時の未送信コミットを回収します。
通信やロック待ちの時間は別途かかります。同期結果は `~/.local/state/obsidian-vault-sync.log` で確認できます。
別のパスのVaultにはこの予約を設定せず、`sync` でも本番Vaultを操作しません。

## 健康記録をMCPから使う

**食事と体重はそれぞれ `ログ/食事ログ.md` と `ログ/体重記録.md` を使います。**
同じ食事の訂正では一覧と日付別の詳細をまとめて `replace` で更新します。
保存後の `dashboard_status` はダッシュボード再生成の結果です。`error` でもノート自体は保存済みなので、同じ記録を再追加しません。

| ツール | 用途 |
|---|---|
| `health_status` | 歩数・睡眠・総消費の同期状況とタイマー稼働を確認 |
| `health_day(date)` | 指定日のアプリ形式の記録を取得。食事・体重の台帳は対象外 |
| `health_record(record_id, kind, occurred_at, text, value)` | アプリ形式で新規保存する既存クライアント向け。食事・体重の台帳更新には使わない |

`kind`は`meal`・`weight`・`steps`・`sleep`、数値の単位はkg・歩・分です。`record_id`には送信ごとのUUIDを指定し、再試行は同じIDと内容を使います。`occurred_at`は `2026-11-06T12:00:00+09:00` のように秒とUTCオフセットを含めます。不明な数値は`null`です。歩数0は本人が確認できた場合だけ入力します。記録がなければ未記録として扱い、0歩や目標未達へ読み替えません。

保存処理は隣接するhealth-logアプリの`server.py`内のStoreを共用し、HTTPサーバーは起動しません。依存パッケージは増やしません。既存同期と同じロック、UUIDの再送判定、上書き拒否を使います。返された`id`は既存の`fetch`で読み取れます。保存応答はVault内のファイル作成を確認したもので、他端末へのGit同期完了ではありません。

`health_day`の対象は新しいアプリ形式のノートだけです。既存の食事・体重台帳や会話から作成した自由形式の健康ノートは、`search`と`fetch`で併せて確認してください。記録が0件でも、その日の食事や歩数が0とは限りません。日次の完全性は保証せず、歩数の観測値を合算しません。同じ最新時刻の観測が複数あれば全件を返し、勝手に1つを選びません。訂正ノートの自動適用や栄養値の推定は行いません。不正な形式の件数は`skipped_invalid`で示します。

Google Healthの取得結果も同じ形式で読み、`source: google_health`、対象日、取得時刻、欠測状態を返します。取得元がGoogle Fitかは未確認として扱います。Google用のトークンを受け取るMCPツールは追加しません。

確認用の一時Vaultを使う検証は、既存環境のPythonから `python verify_health.py` で実行できます。stdioとHTTPの両方で保存・再送・取得、欠測と0、歩数非加算、入力制限と同期ロックを確認します。実Vaultへ架空の記録を作りません。

## ラズパイでの導入

Python 3.13、mise、systemdのユーザーサービスを使います。
依存は `uv.lock` で固定し、Takumi Guard、7日の公開待機期間、ビルド無効を設定しています。

```sh
cd ~/src/dotfiles
bash install/apps/obsidian-mcp.sh
systemctl --user status obsidian-mcp.service
```

配置先は `~/obsidian-vault` です。
そのディレクトリが存在しなければ、空のvaultを作らず登録を保留します。
別のvaultを指定する場合は `OBSIDIAN_VAULT=/absolute/path` を付けて実行します。
ラズパイでは、systemdユーザータイマーが5分ごとに `~/.local/bin/obsidian-vault-sync` を起動します。
同期先はprivateの `parin1213/obsidian-vault` です。
`vault_sync` が有効なLinuxでは、`chezmoi apply` で同期タイマーを登録します。
アプリの導入対象は `.chezmoidata.toml` の `envs.raspi.apps` で管理します。
既存のHome Assistantは独立して稼働します。

接続先はラズパイ内の `http://127.0.0.1:8765/mcp` です。
外部からの接続は受け付けません。
SSHログインを閉じても動かすには `loginctl show-user "$USER" -p Linger` が `Linger=yes` であることを確認します。

## Web版ChatGPTとClaudeへの接続

共通の接続先は `https://raspi4.tailee8e63.ts.net/mcp` です。
GitHub OAuthでログインし、設定したGitHub user IDに一致する本人だけがツールを使えます。
[FastMCPのGitHubProvider](https://gofastmcp.com/integrations/github)がOAuthを扱い、
[Tailscale Funnel](https://tailscale.com/docs/features/tailscale-funnel)が認証入口の8766番ポートをHTTPSで公開します。
8765番ポートはラズパイ内のMCP接続専用です。

1. GitHubのOAuth Appを登録する。Homepageは `https://raspi4.tailee8e63.ts.net`、callbackは `https://raspi4.tailee8e63.ts.net/auth/callback` にする。
2. 公開値を `home/.chezmoidata.toml` の `obsidian_mcp` に設定し、ラズパイで `chezmoi apply` する。
3. Windowsで `powershell -NoProfile -ExecutionPolicy Bypass -File "$HOME/.local/bin/obsidian-mcp-oauth.ps1"` を実行し、Client Secretを入力する。
4. ラズパイで `bash ~/src/dotfiles/install/apps/obsidian-mcp.sh` を実行する。署名鍵と保存用の暗号化鍵は初回だけ生成する。
5. 認証なしのMCPリクエストが拒否されることを確認してから `tailscale funnel --bg 8766` を実行する。
6. ChatGPTとClaudeのカスタムMCPに共通URLを登録し、GitHubで本人ログインする。
7. 各チャットで検索と新規保存を行い、Obsidian側の実ファイルまで確認する。

Client SecretはSSHの標準入力で送り、ラズパイの `~/.local/share/obsidian-mcp/credentials/` に `systemd-creds` で暗号化保存します。
systemdのユーザーサービスが起動時にユーザー専用の実行時ディレクトリへ復号し、終了時に破棄します。
OAuthの登録情報とトークンは暗号化した永続ストアへ保存します。
暗号化鍵を削除・再生成すると保存済みの認証情報を使えなくなるため、既存の鍵は維持します。

### チャット側の登録

共通の入力値は、名前「個人Obsidian」、URL `https://raspi4.tailee8e63.ts.net/mcp`、認証「OAuth」です。
OAuthクライアントの方式を選べる場合は「自動登録（DCR）」を使います。
GitHub OAuth AppのClient IDとClient SecretはラズパイがGitHubと接続するためのもので、チャット側の入力欄には設定しません。

- [ChatGPT](https://developers.openai.com/api/docs/guides/custom-mcp-server): [Plugins](https://chatgpt.com/plugins) の＋から「Add custom MCP server」で登録し、作成したプラグインをインストールします。新しいチャットで `@個人Obsidian` を選びます。
- [Claude](https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp): 「Customize → Connectors → ＋ Add → Add custom connector」で登録します。GitHubに接続し、チャットの＋からコネクターを有効にします。

前提: ラズパイのMCP・認証入口・同期タイマー・Funnelが稼働し、GitHubの `parin1213` でログインできること。

1. 各チャットで「ノートを『Obsidian』で検索して」と依頼する → 個人vaultの検索結果が返る。
2. 「Notes/チャット接続確認-YYYY-MM-DD.md に、この接続確認の要点を新規保存して」と依頼する → 作成した相対パスが返る。同名があれば別名にする。
3. ラズパイの自動同期または `sync` 完了後、Obsidian端末でも同期して保存先を開き、会話で保存した内容を確認します。

検索や保存が失敗した場合は、どのチャットのどの操作で止まったかと、画面のエラー文で切り分けます。

## 検証

```sh
cd ~/src/dotfiles/install/apps/obsidian-mcp
~/.local/bin/mise exec uv@0.11.8 -- uv run --frozen --python /usr/bin/python3 --no-build verify.py
~/.local/bin/mise exec uv@0.11.8 -- uv run --frozen --python /usr/bin/python3 --no-build verify_http.py
```

検証は一時ディレクトリへラズパイの実測を記したノートを作り、終了時に破棄します。
実vaultのノートは使いません。
同じPython環境の `python -m unittest test_vault_sync test_attachments test_notes test_health_status` で見出し、リンク、タグ、台帳の優先表示、編集中の競合、保存失敗時の復旧、同期予約を検証します。
Linuxでは `python verify_sync.py` で一時VaultとローカルのGitリモートを使い、実際の30秒待機、再起動、即時同期、二重実行の防止、Push失敗後の再送を確認します。
`verify.py` はstdioで検索、保存、取得、入力制限を確認します。
`verify_http.py` はサーバーを起動し、HTTPで画像の新規保存と取得、元画像とのバイト列の一致も確認します。

認証入口の検証は別の仮想環境で実行します。

```sh
cd ~/src/dotfiles/install/apps/obsidian-mcp/gateway
~/.local/bin/mise exec uv@0.11.8 -- uv sync --frozen --no-build --python /usr/bin/python3
.venv/bin/python -m pytest -q
.venv/bin/python ../verify_gateway_http.py
```

`verify_gateway_http.py` は8765番の既存MCPへ、実際のHTTP経路で接続します。
GitHub APIだけを公開プロフィール由来のfixtureに置き換え、本人の検索成功、別人の一覧非表示・実行拒否、未認証・無効トークンの拒否を確認します。
検索語は検証専用で、ノートを作成・変更しません。`--image Attachments/図.png` を付けると、指定した既存画像が認証入口から取得できることも確認します。
GitHubの実際のログインとChatGPT・Claudeからの疎通は、本人操作で別途確認します。

## 接続に使う認証

- ラズパイのGit同期には、このリポジトリだけに書き込めるdeploy keyを使います。秘密鍵はラズパイ内の `~/.local/share/obsidian-vault/id_ed25519` に置き、他端末へコピーしません。GitHubのホスト鍵は公式APIの公開鍵で照合します。
- GitHub OAuth Appの本人登録と、ChatGPT・Claudeでの本人ログイン。

## 既知の制約

- 検索はノート名と本文の部分一致です。画像内の文字は検索しません。
- 隠しファイルとシンボリックリンクは対象外です。Markdownは1ノートあたり256KiBまでです。
- 見出しは `#` 形式、リンクは本文のwikilinkと一般的なMarkdownの内部リンクに対応します。コードブロックは除外します。プラグイン独自の文法やObsidian本体の索引とは差があります。
- 検索と集計は読めないノートをスキップします。入れ子のYAMLオブジェクトはプロパティ一覧の対象外です。
- Web版ChatGPT・ClaudeでカスタムMCPを使える契約と権限が必要です。
- 健康ダッシュボードとグラフだけが競合した場合は、統合した記録から再生成します。元の記録や他のノートが競合した場合はマージを中断し、`~/.local/state/obsidian-vault-sync.log` に記録します。
