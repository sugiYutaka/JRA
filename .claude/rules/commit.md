# コミット作成手順（claude-marketplace 専用）

`/aidd:commit` が同梱する既定の規約（[plugins/aidd/skills/commit/commit-rule.md](../plugins/aidd/skills/commit/commit-rule.md)）とは別物です。混同しないでください。

コミットメッセージは **[Conventional Commits](https://www.conventionalcommits.org/)** 形式で記述する。

## 形式

```text
<type>(<scope>): <subject>

[body]

[footer]
```

- 1 行目（subject）は 100 文字以内
- type は必須、scope は推奨
- subject は日本語・現在形（「〜を追加」「〜を修正」）
- body は自由記述。省略してもよい

## type の使い分け（このリポジトリの特化ルール）

このリポジトリはほぼすべてが Markdown / YAML だが、**スキル・エージェント・テンプレート・marketplace 定義は「配布物（プロダクト）」であり、`docs` ではない**。type は以下の基準で選ぶ。

| 変更対象 | 使う type |
| --- | --- |
| スキル・エージェント・テンプレートの新規追加 | `feat` |
| スキル・エージェント・テンプレートの動作/内容の不具合修正 | `fix` |
| スキル・エージェント・テンプレートの機能を変えない整理・移設 | `refactor` |
| 説明文書（ルート README・plugins README・docs/meta・docs/values・docs/policies・docs/adr） | `docs` |
| marketplace.json・plugin.json などの登録・バージョン管理 | `chore` |
| GitHub Actions 等の CI 設定 | `ci` |

判断に迷ったら「新規プロジェクトがこの変更の影響を受けるか」で分ける。受けるなら配布物の変更（`feat` / `fix` / `refactor`）、受けない（読み物が変わるだけ）なら `docs`。

### type 一覧（固定）

`feat` / `fix` / `docs` / `style` / `refactor` / `perf` / `test` / `chore` / `ci` / `build` / `revert`

この 11 種以外（`update:`・`delete:` 等）は使わない。削除は内容に応じて `refactor`（整理）か `chore`（不要物の除去）を使う。

## scope 一覧

- プラグイン単位: `aidd`・`config`・`project`
- プラグイン横断: `plugins`
- ハーネスエンジニアリング文書: `meta`
- 価値・方針（`docs/values/`・`docs/policies/`）: `docs`
- マーケットプレイス定義（`.claude-plugin/`）: `marketplace`
- 横断: `docs`, `deps`, `ci`

特定スキル・エージェントの変更は scope をプラグイン名にし、subject にスキル名を含める。

例:

```text
feat(aidd): pr-create スキルを追加
fix(aidd): pr-review の diff 取得で resolved スレッドが除外されない問題を修正
refactor(project): init-repo の CLAUDE.md の雛形から重複した記述を整理
docs(meta): レビュー方針に AI レビューの適用範囲を追記
chore(marketplace): 新規プラグインを marketplace.json に登録
```

## 責任

最終的なコミット内容の責任は実行者（コミットを作った人間 / AI を動かした開発者）が持つ。