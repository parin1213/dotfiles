# dotfiles の設計方針

ここは chezmoi のソース。構成図、マシン追加、設定の拡張手順は [README](README.md#アーキテクチャ) を参照する。

## 反映したもの ＝ GitHub の `master`（絶対順守）

**この端末だけに反映する場合も、必ず GitHub の `master` から同じ状態を再現できるようにする。**
未コミットの変更、未統合のブランチ、push していないローカルの `master` から実環境に反映してはならない。

1. `git fetch origin` で最新の状態を取得する。変更を検証してコミットし、作業ブランチを使った場合は `master` に統合する。
2. `git log --oneline origin/master..master` と `git diff --stat origin/master master` で送信内容を確認し、`git push origin master` を実行する。
   担当や目的が分からない変更をまとめて送らない。履歴が分岐したら差分を確認して統合する。強制 push は禁止。
3. `git ls-remote origin refs/heads/master` で GitHub のコミット ID を取得する。別の端末では `master` 上で `git pull --ff-only origin master` を実行する。
   反映する各端末で `master` と `HEAD` が GitHub の ID に一致し、反映対象に未コミット・未追跡の変更がないことを確認する。
4. 一致を確認してから依頼された端末に反映する。chezmoi 管理下では対象の `chezmoi diff` を確認して `chezmoi apply` を実行する。
   アプリが実際に読む場所で結果を確認し、GitHub のコミット ID と確認した反映先を報告する。

**統合・push・照合のどれかができなければ反映を止める。反映先の検証まで済む前に完了と報告してはならない。**
すでに反映済みの差分を見つけたら、実環境を上書きせず、変更の内容と担当を確認してから `master` に取り込む。

## 環境ごとの設定

- `os` はセットアップの入口を決める。`bootstrap` は OS ごとのスクリプトに処理を渡す。
- `machine` はホスト名の表記ゆれをまとめた端末名。表示と SSH の自己参照判定に使う。
- `env` は OS と端末に対応する設定表の行を選ぶ。
- `weight` は mise で導入するツールの範囲を決める。
- `apps` は環境に追加するアプリを列挙する。Docker や SSH などの前提機能は個別のフラグで管理する。

`machine` と `env` の判定は `home/.chezmoitemplates/profile` に集約する。
設定値は `home/.chezmoidata.toml` に全環境分を明示し、テンプレートやインストーラで再判定しない。
端末専用のスクリプトは作らない。新しい判定が必要なら複数案を提示する。夜間自走中は設計を自分で決める。

## 導入と管理範囲

- OS パッケージは公式チャネルから導入する。各処理は再実行できるようにし、実行内容を `==>` で 1 行記録する。
- Linux の環境差は `install/linux.sh` が `DF_*` を読んで扱う。アプリ固有の処理は `install/apps/<name>.sh` に閉じ込める。
  アプリに必要な前提機能は設定表で有効化し、あるアプリの失敗で他のアプリの導入を止めない。
- chezmoi 管理下の設定はソースを編集する。アプリが書き換える値を保持する場合は、強制反映の前にソースへ取り込む。
- 実行時の状態や秘密情報は chezmoi で管理しない。Home Assistant なら Compose の定義だけを管理する。
