---
name: supply-chain-security
description: 言語やパッケージ管理ツールを導入するときや、依存関係の検査・パッケージの公開設定を見直すときに使う。
---

# 依存関係と公開手順の確認

## パッケージの取得

- npm / pnpm、PyPI（pip / uv / Poetry）、RubyGems（Bundler）、Go modules、Packagist では Takumi Guard（`*.flatt.tech`）の対応を確認し、対応する registry や index を設定する。社内や個別のレジストリはプロジェクト単位で除外する。
- ブロックだけなら匿名で使う。追跡や感染通知に使うトークンは chezmoi のシークレットとして管理し、平文でコミットしない。
- 公開直後の版を避ける。pnpm は `minimumReleaseAge: 4320`（3 日）を基準に自作パッケージを除外し、uv は `exclude-newer = "7 days"` を使う。相当する機能がなければ理由を記録し、取得時の遮断や個別検査で補う。

## 検査

- 各言語のロックファイルを `osv-scanner` で検査する。未対応の形式や、crates.io のように取得時の保護が不足する場合は `cargo-audit`、`pip-audit`、`bundler-audit` などを追加する。
- 秘密情報の混入は `gitleaks` で検査する。

## ビルドと公開

- ロックファイルをコミットし、ランタイムとパッケージ管理ツールのバージョンを固定する。
- postinstall やビルドスクリプトは既定で無効にし、必要なものだけを許可する。pnpm なら `onlyBuiltDependencies` などを使う。
- 自分が公開するパッケージでは OIDC（Trusted Publishing）を使い、provenance / attestation を付ける。アカウントは FIDO による二要素認証で保護する。

## 環境への反映

ツールは mise、各設定は chezmoi、検査は `supply-chain-audit` に組み込む。対象環境で取得先と待機期間を確認し、実際のロックファイルで検査を実行する。
