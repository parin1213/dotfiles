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

### Windows で「Stream Deck Neo 2」が表示されたとき

| 観察した状態 | 確認と対処 |
|---|---|
| デバイス一覧に実機だけがあり、実機のキーが使える。Desk の接続報告には未接続の Neo もある | 対応は完了。SDK 3.0.1 はプラグインの起動時に知らされた機器と、その後に認識した機器を保持する。切断時は接続フラグがオフになる。Desk はこの一覧を10秒ごとに記録するため、未接続の件数だけを見て登録を解除したりアプリを再起動したりしない。 |
| GUI に Neo が2件あり、片方は「デバイスが見つかりません」と表示される | 下の手順で、両方の登録とプロファイルを照合する。表示名の末尾の数字だけでは対象を選ばない。 |
| Windows に実機があり、アプリでは接続台数が不足している | 上の `-CheckOnly` で確認する。既存の `streamdeck-heal` が扱う症状。アプリの自動再起動中は実機の全キーが一時使えなくなる。 |

1. 環境設定のデバイス一覧で、ファームウェアと実機のシリアルが表示される登録を確認する。プロファイル一覧で、それぞれの登録に属する名前と数を控える。このPCの実機側の構成は「通常」「エンジニアリング（ターミナル）」「エンジニアリング（VS Code）」「Default Profile」の4件。未接続側にも同名の Default Profile があり得る。
2. GUI の「すべてをバックアップ」で現在の全件を保存する。未接続側の手編集したプロファイルは個別にもエクスポートする。全体バックアップが開け、両側のプロファイルを収録しているか確認する。現在の内容まで確かめるには、バックアップの `Profiles/` と `%APPDATA%\Elgato\StreamDeck\ProfilesV3` の相対パス・ファイルのハッシュを照合する。個別インポートは対象のプロファイルを追加する。全体復元は既存プロファイルを上書きし、プラグインは別に管理される。[Elgato のバックアップ・復元手順](https://help.elgato.com/hc/en-us/articles/360048424432-Elgato-Stream-Deck-How-to-Back-Up-and-Restore-Profiles)
3. 機器の対応と保全範囲が確かで、未接続側の登録と付属プロファイルを取り除く場合だけ、GUI でその機器の登録解除を選び、確認画面の対象を照合する。登録そのものを元に戻せるかはプロファイルの復元では検証できない。対象に迷う場合、または登録まで元に戻す必要がある場合は、確認画面で中止する。
4. GUI に実機が1台、実機用の全プロファイルが残り、Desk の接続済み Neo が1台であることを確認する。実機のシリアル、機器識別子、ボタンに割り当てたコマンドは共有資料から省く。

GUI で再び2台になったら、気づいた時刻と直前の USB 切替・スリープ復帰の有無を記録する。アプリを再起動する前に `%APPDATA%\Elgato\StreamDeck\logs\StreamDeck*.log` の当該時刻で、接続時の `serial number` が実機の値か機種名か、続いて標準プロファイルが追加されたかを確認する。過去の全体バックアップに同じプロファイルIDがあれば、その時点ですでに存在したと分かる。USB の接続経路を切り分ける場合は、作業の区切りに PC 直結で同じ復帰条件を比較する。配線を切り替えている間はキーが使えない。[SDK 3.0.1 の接続状態](https://github.com/elgatosf/streamdeck/blob/%40elgato%2Fstreamdeck%403.0.1/packages/plugin/src/plugin/devices/device.ts)・[機器一覧の実装](https://github.com/elgatosf/streamdeck/blob/%40elgato%2Fstreamdeck%403.0.1/packages/plugin/src/plugin/devices/store.ts)・[Elgato の USB 接続の切り分け](https://help.elgato.com/hc/en-us/articles/14006356917773-Elgato-Stream-Deck-Keys-show-Elgato-logo-or-appear-blank)

### Windows で Neo の誤登録を追跡する

`streamdeck-observe` はログオン中に毎分1回、通常権限の Windows PowerShell を非表示で起動する。バッテリーでも動作し、1回50秒で打ち切る。同時起動は1つ。観測対象は読み取り専用で、出力先はローカルの `~/.local/state/streamdeck-observe/`。アプリの再起動を行う既存の `streamdeck-heal` は別タスク。記録器を止めても復旧処理は動く。

- `neo.jsonl` は現行、`neo.previous.jsonl` は直前の世代。各4 MiB、合計8 MiB。上限に達すると古い世代を上書きする。保持日数は発生量によって変わる。
- Stream Deck のログは調査時点で現行を含む11本。Desk の接続報告は10秒ごとに上書きされる。Windows の System も循環式。異常に気づいたら、まず前後の記録をローカルで確認する。
- シリアル、親ハブのインスタンスIDは大文字にそろえた SHA-256 の先頭12桁を照合に使う。機種名そのものは「機種名」と表示する。照合値も同一機器の追跡ができるので、外部に貼るときは伏せる。

#### 再発時に見る順番

1. GUI の状態を確認して、気づいた時刻と、実際にスイッチを押した時刻を控える。次のコマンドで記録を時刻順に読む。時刻はオフセット付き。前回の10秒前から重ねて取得するため、同じ時刻・種類・識別子のイベントは1回として扱う。
2. `events` の「検出」「接続」の `key`（アプリの識別子）と `serial`（アプリが報告したシリアル）、`usb.key`（Windows の USB インスタンス末尾）、`profiles.Name`（Neo の親設定の識別子）を比較する。普段は同じ値で、実機側の `Count` は4。「機種名」が接続ログに現れ、その後プロファイルにも増えれば、機種名による別登録を疑う。起動時から存在する登録は過去のバックアップとも比較する。
3. 直前の「切断」、`usb.arrival`（最終接続）、`path`（ポート経路）、`hub` と `hubModel`（直上の親）、電源42・107・1（スリープ・復帰関連）、506・507（モダンスタンバイ関連）、`appStart`、自動復旧開始・再接続確認を照合する。アプリ開始時刻と復旧記録が重なれば自動復旧による再起動が候補。アプリの画像・色書き込み失敗数 `writeErrors` は同じ時間帯の参考値で、別機器も含み得る。
4. `desk.current` が真で `ageSec` が0〜45秒なら接続台数を参照する。`offline` だけが残った場合は上の表を使う。欠測の `gaps`、観測間隔、ログの世代も確認する。

```powershell
$dir = "$HOME\.local\state\streamdeck-observe"
$rows = Get-Content -LiteralPath "$dir\neo.previous.jsonl","$dir\neo.jsonl" -Encoding UTF8 -ErrorAction SilentlyContinue | ConvertFrom-Json
$rows | Select-Object -Last 10 | ConvertTo-Json -Depth 7
$rows.events | Sort-Object at | Select-Object -Last 30 | Format-Table at,event,key,serial
$rows | Where-Object { $_.profiles.Name -contains '機種名' -or $_.events.key -contains '機種名' -or $_.events.serial -contains '機種名' } | Select-Object -First 1 | ConvertTo-Json -Depth 7
```

初回は5分、以後は最大1時間遡る。各ログの末尾2 MiB、1回の最新150イベントまで。停止中・書き込み遅延・ログの更新や消失・短い抜き差しで見落とすことがある。USB 切替器の物理操作、電源品質、機器内部の応答は直接取得できない。同じ経路でハブが復帰した場合もある。SDK の機器一覧とアプリの保存済み登録件数は別々に確認する。

#### 記録の開始・停止と元に戻す方法

Windows PowerShell で実行する。新規導入時だけ dotfiles のルートで `chezmoi apply --exclude=scripts "$HOME\.local\bin\streamdeck-observe.ps1"` の後に `powershell.exe -NoProfile -File .\streamdeck\register-observe.ps1` を実行する。登録は手動で、既存タスクを上書きしない。

| 操作 | コマンド |
|---|---|
| 状態と前回結果（0で正常終了） | `Get-ScheduledTaskInfo -TaskName streamdeck-observe` |
| 保存せず1回確認 | `powershell.exe -NoProfile -File "$HOME\.local\bin\streamdeck-observe.ps1" -CheckOnly` |
| 次回から停止（実行分は完了まで待つ） | `Disable-ScheduledTask -TaskName streamdeck-observe` |
| 再開 | `Enable-ScheduledTask -TaskName streamdeck-observe` |
| 観測開始前の動作に戻す | 停止後、`Unregister-ScheduledTask -TaskName streamdeck-observe` でこのタスクだけを解除する。記録とスクリプトは残り、再登録できる。 |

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
