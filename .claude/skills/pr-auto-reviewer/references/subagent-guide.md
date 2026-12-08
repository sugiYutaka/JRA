# サブエージェント定義の標準

> 新しい観点のサブエージェントを追加・修正するときのみ参照する（通常のレビュー実行では不要）。

本プラグイン同梱のエージェント（`agents/<name>.md`）と、利用先プロジェクトが「プロジェクト定義」観点を追加・上書きするときの `.claude/agents/<name>.md` の両方で、フロントマターには次の標準ルールを揃える。

## name

ファイル名（拡張子を除いた値）と frontmatter の `name` を一致させる。サブエージェントの `subagent_type` はファイル名から拡張子を除いた値で参照されるため、不一致だと親スキルからの呼び出しに失敗する。

## tools 標準セット（allowlist）

サブエージェントの権限は `tools` allowlist 型で統一する（列挙したツールだけが使える。`disallowedTools` denylist は使わない）。全観点共通で次の 1 行のみとする。

```yaml
tools:
  - Read
```

- allowlist に `Bash` / `Grep` / `Glob` を含めないことで、`gh` 再フェッチ・`git` 参照・リポジトリの直接探索を frontmatter で構造的に禁止する
- `Read(//tmp/...)` のようなパス指定子付きの allowlist は **Read の実行制限としては機能しない**（Read は確認プロンプトなしで実行される read-only ツールのため、パス指定子による絞り込みが適用されない）。Read 対象の限定は frontmatter ではなく、「サブエージェントへ渡す入力」の「列挙されていないファイルは Read しない」の指示で運用担保する

理由: 親スキルが判定材料を「PR メタ・Issue は prompt 直貼り、diff・規約はファイルパス」で渡すため、サブエージェント側での `gh` 再フェッチ・`git` 参照・リポジトリの直接探索は不要（トークン消費削減と挙動の予測可能性）。

観点固有に Read 以外のツールが必要になる場合は、その理由を agent ファイル本文に明記する。

## 受け取る入力セクション

親スキルが渡すセクションは SKILL.md 末尾「サブエージェントへ渡す入力」で定義される。観点定義の「前提条件」には、その観点に渡る全セクション（`[PR_META]` `[PR_DIFF_FILE]` `[ISSUES]` `[ISSUE_SCOPE]` `[PREVIOUS_FINDINGS]` `[PROJECT_RULES_FILES]` `[EXCLUDED_PATHS]` `[COMMON_RULES]`）を列挙する。

- `[COMMON_RULES]` には SKILL.md「共通判定ルール」節の全文（severity の判定基準・finding の件数上限・既出指摘の再指摘禁止・Issue スコープ外の扱い）が入る。観点定義には **「本書の記述と矛盾する場合は `[COMMON_RULES]` を優先する」を必ず明記する**
- severity 基準・件数上限・再指摘禁止を観点定義側にも書く場合は、`[COMMON_RULES]` の当てはめ（その観点のカテゴリでどう判断するか）として書き、基準自体を書き換えない
- 渡されないセクションがある観点（規約ファイルを受け取らない `bug-logic` / `doc-drift` の `[PROJECT_RULES_FILES]` 等）は、渡されないことを前提条件に書く

## 返す finding のフィールド

フィールドの定義は SKILL.md Step 7「各フィールドのルール」に従い、観点定義側で再定義しない。出力例の JSON には実際に返すフィールドをすべて載せる（`scope` を含む）。

- `scope`: `"in-scope"` / `"out-of-scope"` のいずれか。欠損時は親側が `"in-scope"` として扱うが、その場合 Issue スコープ外の指摘を総合判定から除外できなくなるため、新規の観点定義では必ず返す
- `verdict`: `PASS` / `WARN` / `FAIL` / `SKIP` / `ERROR`。判定材料が取れずレビューが成立しない場合は `FAIL` ではなく `ERROR` を返す（入力欠落はスキル側の問題であり PR のコード品質の問題ではない）