# Stream Deck Neo

Stream Deck Neo のプロファイルとキー画像を生成する。プロファイルは自作プラグインに同梱して Stream Deck に入れるので、chezmoi では配置しない。
`gen-profiles.mjs` は実行したマシンの OS 用のプロファイルを作る。Windows と Mac でキーの配置は同じで、置くアプリと起動の仕方だけが違う。

## 構成

| ファイル | 役割 |
|---|---|
| `make-icons.ps1` | キー画像（144×144 PNG）を `icons/` に作る。Windows のフォントを使うので Windows で実行する |
| `icons/` | 生成済みのキー画像。Mac でも使えるようにコミットしている。ゲーム（原神 / 崩壊：スターレイル）とアプリを開くキー（Obsidian、YouTube Music、Codex アプリ、Windows Terminal、VS Code、Claude Code、Codex CLI、GitHub）は各社のロゴなので含めず、`make-icons.ps1` が手元のアプリ（exe・ストアアプリのパッケージ・Claude Code と Codex は VS Code 拡張の画像）や公式サイトから作る |
| `register-game-tasks.ps1` | 原神 / 崩壊：スターレイルを「最上位の特権で実行」するタスクとして登録する。ゲームのキーはこのタスクを起動するので、UAC を出さずに立ち上がる。管理者として 1 回実行する |
| `start-agent.ps1` | Claude Code / Codex のキーから呼ぶ（`-Kind claude` / `-Kind codex`）。ターミナルが前面なら herdr で見ているペイン（何かが動いていれば同じ Space の新しいタブ）で、そうでなければホームに新しい Space を作って起動する |
| `focus-app.ps1` | アプリが起動していればそのウィンドウを前面に出し、無ければ起動する。ターミナルのキーから呼ぶ |
| `switch-input.ps1` | モニターの入力を DDC/CI で切り替える。PC⇄Mac キーが `-Model U2725QE -Source 0x19`（Dell を TB4 = Mac に）で呼ぶ。`-List` で DDC に応答するモニターの model を出す |
| `make-icons-mac.sh` | Mac のプロファイルで使うアプリのキー画像を作る。Slack・ChatGPT・Ghostty・VS Code・Google ドライブは .app のアイコンから、カレンダーと Notion は公式サイトから。Slack は未読数のバッジを重ねた絵（`icons/badges/`）も作る。Claude Code・Codex CLI・GitHub・YouTube Music・Obsidian は Windows で作ったものを local-pc から持ってくる |
| `start-agent.sh` | Mac の Claude Code / Codex キーから呼ぶ（引数 `claude` / `codex`）。`start-agent.ps1` と同じ動きで、ターミナルは Ghostty |
| `switch-input.sh` | Mac の PC⇄Mac キーから呼ぶ。m1ddc で Dell を DP（PC、15）に切り替える |
| `plugin/` | 自作プラグイン（`io.github.parin1213.desk`）。Infobar の使用率と時計（承認待ちの Space があればその表示）、herdr の Space キー、Claude 5h / 7d、経過時間、PC⇄Mac（Dell の入力を切り替えたあと、こちらの画面もロックする）、アプリキー（Mac は Dock のバッジで Slack などの未読数を右上に出す）、コマンド実行キー（Mac の標準の「開く」は引数付きのコマンドを走らせられないため）、ページキー（右下のページ番号。別のページに承認待ちや Slack のメンションがあればそのページへ飛ぶ）。Space キーは置いた列で 1〜4 番目の Space を出し、押すとその Space に移ってターミナルを前に出す |
| `gen-profiles.mjs` | YouTube Music はブラウザでインストールしたアプリ（PWA）があればそれを、無ければサイトを開くキーにする。プロファイル「通常」「エンジニアリング（ターミナル）」「エンジニアリング（VS Code）」をプラグインの `profiles/*.streamDeckProfile` に作る（git には入れない）。3 つとも同じ 4 ページ（普段使い / AI / 会議中 / リンク）を同じ順で持ち、どのアプリが前にいても同じようにページを開ける。分けるのは、Stream Deck がプロファイル 1 つにアプリ 1 つしか紐付けられず、開いていたページをプロファイルごとに覚えるため（ターミナルでは AI を開いたままにしておける） |

公式プラグインが要るキー（Codex 送信）は空けてある。

## Windows の再接続不良からの自動復旧

`streamdeck-heal` タスクが毎分、Windows の USB 接続状態と Desk プラグインが報告する Neo の接続台数を比較する。Windows には本体があるのにアプリが認識していない状態を60秒以上続けて観測したら、Stream Deck を自動再起動する。検出までの目安は1〜2分。再起動は5分に1回までとし、USB切替中・本体不在・アプリの手動終了・起動後60秒・45秒以上古いプラグイン情報では実行しない。

監視は通常ユーザー権限でログオン中のみ動く。再起動中は全キーが一時的に使えなくなる。Desk プラグインが停止している場合と、アプリが接続済みと報告したまま通信が固まる場合は検出対象外。

- 実装: `home/dot_local/bin/streamdeck-heal.ps1`。`chezmoi apply` が配置し、`run_onchange_after_streamdeck-heal.ps1.tmpl` がタスクを登録する。
- 接続状態: `~/.local/state/streamdeck-device-health.json`。プラグインが10秒ごとに更新する。
- 復旧記録: `~/.local/state/streamdeck-heal/recovery.log`。
- 確認: `powershell.exe -NoProfile -File "$HOME/.local/bin/streamdeck-heal.ps1" -CheckOnly`。状態を表示し、再起動しない。
- 検証: `powershell.exe -NoProfile -File streamdeck/test-heal.ps1` と、`streamdeck/plugin` で `node --test src/device-health.test.js`。

Space キーに出る話題は `~/.local/bin/herdr-topic.mjs`（Claude Code の Stop hook）が会話から Haiku で作り直したもの。

## Mac のキー配置

Mac は仕事で使うので、普段使いのページには使っている時間の長いアプリを置く。ゲームは置かない。

| ページ | 上段 | 下段 |
|---|---|---|
| 普段使い | Slack（未読数）・Google カレンダー・Notion・Google ドライブ | 再生/停止・YouTube Music・PC に切替（切り替えたあとロックもする）・1/4 |
| AI | herdr Space 1〜4 | ChatGPT・（空き）・（Codex 送信の空き）・2/4 |
| 会議中 | マイク・カメラ・挙手・字幕 | チャット・参加者・会議メモ（Notion）・3/4 |
| リンク | Ghostty・VS Code・Claude Code・Codex | GitHub PR・範囲スクショ・ChatGPT・4/4 |

ホットキーは Command を使う（Meet のマイクは ⌘D、範囲スクショは ⇧⌘4）。ロックのキーは置かず、席を外すだけのときは ⌃⌘Q を使う。

どのページも右下をページキー（1/4〜4/4）にそろえる。2〜4 ページ目では押すと 1 ページ目に戻る。AI ページに承認待ちの Space があるとき（Mac では Slack にメンション / DM の件数があるときも）は、そのページの名前と件数を出し、押すとそのページへ飛ぶ。終わったがまだ見ていない Space があるときは、ページ番号の上に小さく「AI 完了」と件数を出し、押すと AI ページへ飛ぶ。Slack に未読のチャンネルがあるだけ（Dock のバッジが「•」）のときは、同じ帯に小さく「Slack 未読」と出すだけで飛ばない。プラグインがページを移れるのは同梱のプロファイルだけなので、プロファイルはプラグインに同梱する。Claude と Codex の使用率は Infobar に出るので、AI ページに使用率のキーは置かない。

## 更新の手順

Mac では 1 の代わりに次を行う（Stream Deck と m1ddc は Brewfile で入る）。

- `bash make-icons-mac.sh`
- `plugin/` で `pnpm install; pnpm build; pnpm run link`
- Stream Deck にアクセシビリティの許可を出す（ホットキーのキーに要る）

1. 新しいマシンでは最初に次の 2 つを行う。アイコンを変えたときは `pwsh -File make-icons.ps1`
   - `Start-Process pwsh -Verb RunAs -ArgumentList '-File', 'register-game-tasks.ps1'`
   - `plugin/` で `pnpm install; pnpm build; pnpm run link`（Stream Deck が再起動する）。プラグインを直したら `pnpm build; pnpm run restart`
2. Stream Deck アプリで、入っている同名のプロファイル 3 つを削除する（同梱のプロファイルは入れ直しても上書きされない）
3. `node gen-profiles.mjs` のあと、`plugin/` で `pnpm run restart`
4. プラグインが起動時に 3 つを 1 つずつ入れようとするので、「プロファイルをインストールしますか」を 3 回許可する。中身が前回と同じなら何も聞かない
5. アプリの紐付けはプロファイルに入っているので、入れれば終わり。「通常」を既定のプロファイルにするのだけは環境設定で行う

## Lacia の移動表示

AI ページの上段4キー（herdr Space）に、元の表示と合成した Lacia を出す。キーの操作と下段の空き・予約枠は変更しない。

- herdr の既存 snapshot が `working` を返す間だけ横に移動する。待機時はその場で止まり、承認待ち（`blocked`）が1件でもあれば通知を優先して非表示になる。取得失敗・Spaceなし・最終取得から5秒以上の場合も非表示。herdr 外のAI実行は検出しない。
- CPU使用率が高いほど移動速度が上がる。CPU 65%以上またはメモリ使用率85%以上で走り、CPU 45%未満かつメモリ使用率75%未満で歩きに戻る。Node のCPU時間と空きメモリを毎秒読み、同じ画像は送り直さない。
- `plugin/src/lacia-frames.json` は動作名ごとの素材。`idle.frames` は待機、任意の `move.frames` は移動用で、各コマは `{ms, png}`（PNGのbase64）。`walk-right` / `walk-left` と `run-right` / `run-left` は方向ごとの歩行・走行素材（各8コマ）。対応する素材が無いときは `move`、さらに無ければ待機素材を使う。
- 描画は `src/lacia.js`、既存機能との接続は `src/plugin.js`。`node --test src/lacia.test.js` を `plugin/` で実行できる。`laciaEnabled: false` をプラグインのglobal settingsに保持すると無効になる。設定を保存する処理は既存どおり全項目を引き継ぐ。
- AI以外のページでは右下のページキーに表示する。30〜90秒ごとに短いしぐさや移動を行い、通知や注記がある間は表示しない。
- キー間の物理的な隙間には描画できない。標準アクションや別プラグインのキーへの合成は行わない。

変更の反映は既存どおり `plugin/` で `pnpm build` → `pnpm run restart`。プロファイルの再生成・削除・再インストールは不要。
