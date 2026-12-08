---
name: pr-auto-reviewer
description: PR 番号を受け取り、複数観点のレビューをサブエージェントに並列実行させ、結果を 1 つの review（要約 body + 行ごとの line comments）として GitHub reviews API で PR に投稿する。PR のセルフレビュー、レビュー依頼、CI からの自動レビューで使われる
argument-hint: <PR番号>
allowed-tools:
  - Bash(gh pr view:*)
  - Bash(gh pr diff:*)
  - Bash(gh issue view:*)
  - Bash(gh repo view:*)
  - Bash(gh api:*)
  - Read
  - Grep
  - Glob
  - Write(//tmp/pr-auto-review-*)
  - Agent
disable-model-invocation: true
---

# PR 自動レビュー

## 前提条件

- `gh` CLI が認証済みである
- カレントディレクトリが対象 PR を持つ Git リポジトリのワーキングツリー内にある
- `$pr_number` に対象 PR の番号が渡されている

本スキル（`pr-auto-reviewer`）は、プラグイン同梱の `dev-tools:pr-auto-review` とは **別スキル**である。本リポジトリの PR レビュー・セルフレビュー・dry-run では必ず本スキルを使う。プラグイン側は旧仕様のまま同居しており、`[COMMON_RULES]` / `[ISSUE_SCOPE]` / `[PREVIOUS_FINDINGS]` を渡さず観点テーブルも異なるため、本リポジトリの `.claude/agents/` の観点定義と噛み合わない（過去の自動レビュー結果を突き合わせる際も、どちらのスキルによる投稿かを観点テーブルの行で判別する）。

## 手順

### Step 1: リポジトリを特定する

```bash
REPO=$(gh repo view --json nameWithOwner -q .nameWithOwner)
```

以降の `gh` コマンドで `--repo "$REPO"` として渡す。**Claude Code の Bash ツールは呼び出しごとに別シェルで起動し、シェル変数は次の呼び出しに持ち越されない**。`REPO` を使う bash ブロックでは、各ブロックの冒頭でこの `REPO=$(...)` を取り直す（または `--repo "$REPO"` を使う gh コマンドと同じ呼び出しにまとめる）。`$pr_number` も同様に、各ブロックの冒頭で対象 PR 番号を代入してから使う（例: `pr_number=1170`）。

### Step 2: PR メタ情報を取得する

```bash
gh pr view $pr_number --repo "$REPO" --json title,body,author,baseRefName,headRefName,files,additions,deletions
```

取得した内容は **この Step 以降で再取得しない**。サブエージェントに渡すのは `title` / `author` / `baseRefName` / `headRefName` / `files` / `additions` / `deletions` のみで、**`body`（PR 説明文）は渡さない**。`body` を `--json` に含めているのは Step 4 の Issue 番号抽出に使うためであり、判定材料ではない（PR 説明文はレビュー対象外。Step 6 の観点テーブル注記および「対象外」節を参照）。サブエージェントに PR 説明文を見せると、観点テーブルに無い PR メタへの指摘が生成される経路になる。

### Step 3: 差分を取得する

```bash
# diff と同じ時点の head commit をペアで取得する。値を控え、Step 8-5 のブロックで commit_id に実値として入れる（シェル変数はブロック間で持ち越されない）。
COMMIT_SHA=$(gh pr view $pr_number --repo "$REPO" --json headRefOid --jq '.headRefOid')
echo "COMMIT_SHA=$COMMIT_SHA"
DIFF_FILE="/tmp/pr-auto-review-${pr_number}.diff"
gh pr diff $pr_number --repo "$REPO" > "$DIFF_FILE"
# diff が空（取得失敗）なら、後続を続けても全観点が検証不能になるだけなのでここで止める
if [ ! -s "$DIFF_FILE" ]; then
  echo "[pr-auto-reviewer] diff が空です。PR 番号・権限を確認してください。" >&2
  exit 1
fi
```

上記 bash が `exit 1` した（diff が空 = 取得失敗）場合は、**後続の Step に進まずスキルを中断する**（`exit 1` は bash プロセスが終了するだけでスキル自体は止まらないため、この地の文の指示で中断を担保する）。PR 番号・権限を確認し、必要なら Step 1 からやり直す。

diff は `$DIFF_FILE` に保存し、後続の Step 6 / Step 8 では **ファイルパスのまま受け渡す**。**diff の内容を prompt や地の文に貼り直さない**（貼り直し自体が要約・省略の原因になる。diff が大きい PR では全文の貼り直しが 1 ターンの出力上限を超えて物理的に成立せず、`@@ -a,b +c,d @@` の hunk メタ行が消えて行番号を特定できなくなり、finding の `line` が `null` になって Step 8-1 の hunk 範囲計算も成立しない）。

line comment の行位置はこの diff から計算するため、review 投稿時の `commit_id` は **この diff を取得した時点の `COMMIT_SHA`（= head commit）に固定** する。Step 8 で最新 commit を取り直してはいけない。間に新しい push が入った場合、Step 3 の diff で計算した行位置と新 commit の diff がズレて、line comment が別の行に付く / reviews API が 422 になる（GitHub REST docs も "Not using the latest commit SHA may render your review comment outdated if a subsequent commit modifies the line you specify as the position." と注意しており、行位置を計算した diff と同じ commit を指すのが正しい）。

#### レビュー対象外パス（ClaudeDesign 生成物・design-handoff 由来）

以下のパスは ClaudeDesignが生成・管理する成果物であり、手動レビュー・自動レビューの対象にしない。これらへの指摘は恒常ノイズになるため、レビュー結果から除外する。

| 分類 | パスパターン | 適用範囲 |
|---|---|---|
| ClaudeDesign 生成物 | `.design-sync/` 配下 | 全観点 |
| ClaudeDesign 生成物 | `frontend/.ds-build/` 配下 | 全観点 |
| ClaudeDesign 由来の画面要素チェックリスト | `docs/designs/pages/*/elements.md` | doc-drift 観点のみ |

- 実際の除外は **Step 6** で行う（後処理で finding を消すのではなく、そもそもレビューさせない）: 起動判定で除外パスのみの観点は起動させず、混在差分では `[EXCLUDED_PATHS]` 指示で判定対象から外す。diff は allowed-tools の制約で加工・書き換えできないため分割せず共有し、除外はサブエージェント側で行う。
- **スコープ外（従来どおりレビュー対象）**: 上記以外のディレクトリ、`elements.md` 以外の `docs/`（ADR・PRD・`docs/designs/pages/*/design.dc.html` 等）、および `.ds-sync/`（完全に gitignore 済みで差分に出ないため除外リストに含めない）。

### Step 4: 関連 Issue を取得する

PR 本文から `#\d+`, `Closes #\d+`, `Fixes #\d+`, `Refs: ?#\d+` のいずれかのパターンで Issue 番号を抽出し、各 Issue を取得する。抽出した番号は `$ISSUE_NUMBER` に代入してから渡す（`<番号>` のように直書きすると shell が `<` `>` をリダイレクト演算子と解釈して構文エラーになる）。

```bash
# ISSUE_NUMBER に抽出した Issue 番号を代入する（例: ISSUE_NUMBER=1006）
gh issue view "$ISSUE_NUMBER" --repo "$REPO" --json title,body
```

関連 Issue が 1 件もなくても処理を止めない（空配列で先に進む）。

#### Issue のスコープを抽出する

取得した Issue 本文から、レビュー範囲の判定に使う「対象」「対象外」を抽出し、`ISSUE_SCOPE` として控える（Step 6 で `[ISSUE_SCOPE]` として渡す）。

- **対象**: 受け入れ条件・完了条件・作業内容に挙がっている領域（画面名・機能名・ファイル群）
- **対象外**: Issue が明示的にスコープ外と宣言した領域。「対象外」「スコープ外」「本 PBI では対応しない」「本 issue では扱わない」等の記述を拾う（`chore.yml` / `pbi.yml` / `sbi.yml` の「スコープ外」セクションもここに該当する）

関連 Issue が 0 件の場合、または上記の記述が本文から読み取れない場合は `ISSUE_SCOPE` を `（判定不能。全差分をスコープ内として扱う）` とする。**推測でスコープ外を作らない**（誤って全差分を対象外に落とすと指摘が全滅するため）。

### Step 4-2: 既存のレビュー結果を取得する

同一 PR への再実行で、既出の指摘を蒸し返さないための入力を集める。本スキルが過去に投稿した review と、それに紐づく line comment（人間の返信を含む）を取得する。

```bash
REPO=$(gh repo view --json nameWithOwner -q .nameWithOwner)
# pr_number はこのブロック冒頭で対象 PR 番号を代入する。

# 過去に本スキルが投稿した review の body
gh api --paginate "/repos/$REPO/pulls/$pr_number/reviews?per_page=100" \
  --jq '.[] | select((.body // "") | startswith("## PR 自動レビュー結果")) | {id, submitted_at, body}'

# line comment（人間の返信も含む。in_reply_to_id を持つものが返信）
# line は outdated なコメント（前回指摘の修正を push した後など、diff 上の位置を失ったもの）で null に
# なり original_line だけが残る。再実行時はまさにこの状態になるため、必ず original_line にフォールバックする
gh api --paginate "/repos/$REPO/pulls/$pr_number/comments?per_page=100" \
  --jq '.[] | {id, in_reply_to_id, user: .user.login, path, line: (.line // .original_line), body}'
```

- **`--paginate` で全ページを取る**。1 ページ（100 件）だけだと、コメントが 100 件を超えた PR で新しい側の指摘が `[PREVIOUS_FINDINGS]` に載らず、既出の指摘が再投稿される（API は古い順に返すため）
- `--paginate` は jq をページごとにかけるため、`[...]` で囲まず **1 件ずつ流す形**にする（囲むと配列がページ数ぶん並ぶ）

取得結果を次の形に整形して `PREVIOUS_FINDINGS` として控える（Step 6 で全観点に直貼りする）。diff と違って行位置の計算には使わないため、`body` は先頭 200 字程度に切って渡してよい。

```text
# line comment 由来（行に紐づく指摘）
<path>:<line> [<severity>] <body 先頭 200 字> / 人間の返信: あり | なし

# review body 地の文由来（行に紐づかない指摘・スコープ外の指摘）
(body) [<severity>] <指摘文 先頭 200 字> / 人間の返信: なし
```

- `<severity>` は line comment 本文の先頭に付いている `[Critical]` / `[Warning]` / `[Info]` の prefix（Step 8-3 で親スキルが付けたもの）をそのまま使う。prefix が無いコメント（人間が書いたもの）は severity 欄を `[-]` とする
- **review body 側の指摘も必ず拾う**（`scope: "out-of-scope"` の `Warning`、`file` / `line` が `null` の finding、および **すべての `Info`** は line comment ではなく body に振られるため、line comment だけを整形すると再実行時に既出と判定できず毎回再指摘される）。取得元は Step 4-2 の reviews API の `body` で、[`references/output-format.md`](references/output-format.md) の「本 PR のスコープ外（後日対応）」セクションの箇条書き・**「参考指摘（Info）」折りたたみセクションの箇条書き**・観点テーブル直後の地の文の指摘が対象
  - スコープ外セクションの箇条書きは `` `<path>:<line>` (Warning) — <指摘内容> `` 形式で `path` / `line` / severity が読み取れる。この場合は `(body)` ではなく **line comment 由来と同じ `<path>:<line> [<severity>]` 形式に整形する**（同一箇所の既出判定を効かせるため）
  - **「参考指摘（Info）」折りたたみセクションの箇条書きは `` `<path>:<line>` — <指摘内容> `` 形式なので、`<path>:<line> [Info] <本文先頭 200 字>` に整形する**（`<details>` / `<summary>` タグの行と導入文は指摘ではないので拾わない）。**このパースを省くと、`Info` が毎ラウンド新規扱いで再生成される**（Step 8-1 で `Info` を line comment から外した以上、既出判定はこのセクションからしか効かない）
  - `path` を読み取れない地の文の指摘（`file: null` 由来）は `(body)` 形式で書き、severity が本文に出ていないため severity 欄は `[-]` とする
  - review body には返信を付けられないため、body 由来の行は「人間の返信: なし」で固定する
- 「人間の返信: あり」は、その `path`:`line` のコメントを親とする `in_reply_to_id` が非 null のコメントが 1 件以上存在する場合（＝合意または却下の議論が済んでいる）。`in_reply_to_id` はキー自体が存在しないこともあるため、`null` と「キー無し」を同じ扱いにする（jq は欠損キーを `null` として返す）
- 過去の自動レビューが 1 件もない（初回実行）場合は `PREVIOUS_FINDINGS` を `（前回レビューなし）` とする。**セクションを省略しない**（省略すると「入力欠落」と誤認され検証不能 finding が返る）
- 取得に失敗した場合も `（前回レビューなし）` として先に進む（1 API の失敗でスキル全体を止めない）

### Step 5: プロジェクト設定のパス一覧を作る

リポジトリ直下で、存在するファイルの絶対パス一覧を作る。**親スキルでは中身を Read しない**（読むのは各サブエージェント。親のコンテキスト消費と prompt への貼り直しをなくすため）。

- `.claude/rules/*.md` を Glob で列挙
- `CLAUDE.md` または `.claude/CLAUDE.md`

列挙時は次の 2 つを必ず除外する。

- **存在しないファイル**（Step 6 の「渡すファイル」列に書かれていても実在しなければ渡さない）
- **サイズが 0 バイトの空ファイル**（中身が無い規約ファイルを渡すと、サブエージェントは「規約に明示がないカテゴリは指摘しない」の判断材料を持てないまま規約ファイルが在ると誤認し、解釈が実行ごとに揺れる）

```bash
# 空ファイルを除いて列挙する（-s はサイズが 0 より大きいことの判定）
for f in /path/to/repo/.claude/rules/*.md /path/to/repo/CLAUDE.md; do
  if [ -s "$f" ]; then echo "$f"; fi
done
```

実在を確認したパスの一覧を `PROJECT_RULES_FILES` として控え、Step 6 で観点別に渡し分ける（どの観点にどのパスを渡すかは Step 6 の観点テーブル「渡すファイル」列で定義する）。**渡すファイルは観点テーブルで確定済みであり、実行ごとに増減させない**（渡す規約が変われば指摘面も変わり、同一 PR への再実行で結果が揺れる）。

### Step 6: サブエージェントを並列起動する

Agent ツールを同一メッセージ内に複数並べて並列起動する。`subagent_type` は観点ごとに以下の順で解決する。

1. 利用先プロジェクトの `.claude/agents/<name>.md` が存在する → プレーン名 `<name>` を指定する（プロジェクト定義を優先。同名のプラグイン同梱エージェントより優先される）
2. 存在せず、観点テーブルの「提供元」が「プラグイン同梱」 → `dev-tools:<name>` を指定する（プラグイン `dev-tools` の `agents/<name>.md`）
3. どちらにも無い観点 → 起動対象から外し、出力の観点テーブルから行ごと除外する（「提供元」が「プロジェクト定義」の観点は、利用先が `.claude/agents/` に定義を置いた場合のみ起動される）

```
Agent(
  subagent_type: "architecture",
  description: "アーキ適合性の判定",
  prompt: <末尾「サブエージェントへ渡す入力」テンプレートに沿って Step 2〜5（Step 4-2 を含む）の内容を埋めた文字列>
)
```

各サブエージェントには、PR メタ・Issue・Issue スコープ・既存レビュー結果（Step 2 / Step 4 / Step 4-2 で取得した文字列）を prompt に直貼りし、差分・プロジェクト設定（Step 3 / Step 5）は **ファイルの絶対パスのみ** を prompt に埋め込んで渡す（末尾「サブエージェントへ渡す入力」のテンプレート参照）。**サブエージェント側で `gh` を再実行させない**。**diff の内容を prompt に貼り直さない**（diff が大きい PR では貼り直しの途中で要約・省略が起きて hunk メタ行が失われ、line comment が成立しなくなる。Step 3 の注記参照）。

プロジェクトの `.claude/agents/` ディレクトリ自体が存在しない場合は「プロジェクト定義 0 件」として扱い、Glob/列挙エラーにしない（その場合は起動対象 0 件として Step 6 の ERROR 分岐に入る）。

起動対象が 0 件の場合は Step 7 の集約には進まず、PR 総合判定を `ERROR` とする。その際のコメントには観点エージェントを 1 件も解決できなかったため自動レビューを実行できなかった旨を明記する（コメント本文の組み立ては [`references/output-format.md`](references/output-format.md) の ERROR body テンプレートに従う）。

**観点テーブル**（行順は重要度の高い順。出力コメントの観点テーブルもこの順で固定する）

| subagent_type | 観点 | 重要度 | 起動条件 | 提供元 | 渡すファイル |
|---|---|---|---|---|---|
| `bug-logic` | バグ・論理ミス | クリティカル | 常に | プロジェクト定義 | diff + `CLAUDE.md` |
| `architecture` | アーキ適合 | 重要 | 常に | プロジェクト定義 | diff + `.claude/rules/coding-guidelines.md` + `CLAUDE.md` |
| `coding-rules` | コーディング規約 | 重要 | 常に | プロジェクト定義 | diff + `.claude/rules/coding-guidelines.md` + `CLAUDE.md` |
| `test` | テスト規約 | 重要 | 差分に `*.test.*` / `*.spec.*` がある時のみ | プロジェクト定義 | diff + `.claude/rules/testing.md` + `CLAUDE.md` |
| `doc-drift` | ADR/Docs ドリフト | 参考 | `docs/` 配下（`docs/designs/pages/*/elements.md` を除く）に差分がある時のみ | プロジェクト定義 | diff のみ |
| `storybook` | Storybook 規約 | 参考 | 差分に `*.stories.tsx` がある時のみ | プロジェクト定義 | diff + プロジェクトの Storybook 規約 |

- **「観点」列の文字列は出力コメントの観点テーブルにそのまま転記する**。実行ごとに言い換えない（`テスト規約` を `テスト` / `テスト規約適合` と書き分けると、同一 PR への再実行でテーブルの差分比較ができなくなる）。
- 上表の観点はすべて**プロジェクト定義**（`.claude/agents/<name>.md`）であり、置かれている観点のみが起動される（定義の書き方は [`references/subagent-authoring-guide.md`](references/subagent-authoring-guide.md) を参照）。`bug-logic` / `doc-drift` はプラグインにも同名の定義が同梱されているが、**プロジェクト定義が優先される**（解決順 1）。プロジェクト側に置いているのは、本リポジトリ固有の規約（`CLAUDE.md` のソフトデリート必須・監査ログ追記専用）を判定材料に加えるためと、プラグイン版が旧仕様（検証不能を `verdict: FAIL` で返す・`scope` を返さない・`[COMMON_RULES]` を前提にしない）だからである。**プラグイン側のファイルは編集しない**（マーケットプレイス更新で失われ、他プロジェクトにも影響するため）。
- **現時点のこのリポジトリでは `storybook` 観点の定義（`.claude/agents/storybook.md`）が存在しないため、この観点は常に未起動**であり、出力の観点テーブルにも行が出ないのが期待挙動（解決ルール 3）。
- **`pr-description`（PR 説明文の品質）観点は本スキルでは扱わない**。プラグイン同梱の `dev-tools:pr-description` は実在するが、本スキルは PR のコード差分の品質に観点を絞るため上表に含めず、起動もしない（出力の観点テーブルにも行が出ないのが期待挙動）。上表に無い観点を実行時の判断で追加起動しない。
  - **観点を起動しないだけでなく、PR メタ情報に対する指摘そのものを出さない**。PR 説明文・PR テンプレートのチェックボックス充足状況・PR タイトル・ラベル・Assignee への指摘は、line comment・review body 地の文・Info 折りたたみセクションのいずれにも出さない。サブエージェントが返した場合は Step 7-2 の 0-2 で破棄する。
  - 根拠: `.github/pull_request_template.md` のチェックボックスは該当時・実施時のみチェックする条件付き項目であり、**未チェックが正しい状態でありうる**。過去に「破壊的変更チェックボックスが未チェック」という指摘を繰り返し投稿したが、PR #591 でレビュー自身が誤検知と認めて撤回している。PR 説明文と実装の食い違いは `/self-review` の PR 本文ドリフト検出と `/create-pr` の固有名詞検算が担当する。
- **`.claude/rules/ui-guidelines.md` はどの観点にも渡さない**。`coding-rules` の検出カテゴリ表に UI・デザイントークン・コントラスト・アクセシビリティに対応する行が無く、同観点は「規約に明示がないカテゴリは指摘しない」ため、渡しても finding を生まず Read コストだけが増える（渡し忘れではない）。UI 観点が必要になった場合は `coding-rules` に相乗りさせず、独立した観点として観点テーブルに追加する。
- 「渡すファイル」列は実在パスの確定リストであり、**実行ごとに増減させない**。列に書かれたファイルが実在しない場合のみ、そのパスを外して残りを渡す（Step 5 の実在・非空確認で解決する）。

重要度の意味と総合判定への寄与は Step 7 および [`references/output-format.md`](references/output-format.md) の「観点の重要度」セクションで定義する。「渡すファイル」列の diff は `[PR_DIFF_FILE]` に、規約ファイルは `[PROJECT_RULES_FILES]` に入れるパスを指す。**この列に無いファイルをサブエージェントに渡さない**。Read 対象の限定は frontmatter では強制できないため、この列と入力テンプレートの「列挙されていないファイルは Read しない」指示が実効的な制限になる（[`references/subagent-authoring-guide.md`](references/subagent-authoring-guide.md) 参照）。

**レビュー対象外パス（Step 3）の起動判定**: 起動条件の「差分」判定は、Step 3「レビュー対象外パス」に該当する差分を除いた集合で行う。したがって:

- 起動条件が「常に」の観点（`bug-logic` / `architecture` / `coding-rules`）も、**除外パスを除いた差分が 0 件なら起動しない**（差分が `.design-sync/` 配下・`frontend/.ds-build/` 配下のみ、といったケース）。これにより対象外パスのみの PR ではサブエージェントに一切渡さない。
- パス条件付き観点（`test` の `*.test.*` / `*.spec.*`、`storybook` の `*.stories.tsx`、`doc-drift` の `docs/` 配下）のパス判定でも除外パスを除く。`doc-drift` の `docs/` 判定から `docs/designs/pages/*/elements.md` を除くのは起動条件列に反映済み。
- 除外パスと通常コードが混在して観点が起動する場合は、後述「サブエージェントへ渡す入力」の `[EXCLUDED_PATHS]` で対象外パスの差分を判定から外す。

### Step 7: 結果を集約する

サブエージェントの応答状態を以下に分類して扱う。**1 観点の失敗で全体を止めない**。

- **正常応答**: 下記スキーマで `verdict: "PASS" | "WARN" | "FAIL" | "SKIP" | "ERROR"` を返す。`SKIP` はサブエージェント側が「この PR には該当差分が無い」と判定した条件不該当を意味する。`ERROR` は **サブエージェント側が判定材料を取得できずレビューが成立しなかった**ことを意味する（後述「検証不能ケースの標準形式」）
- **未応答 (ERROR)**: Agent ツール自体がエラー / 返り値が JSON として parse できない / `verdict` フィールドが無い場合は、親側で `{ "agent": "<name>", "verdict": "ERROR", "findings": [], "summary": "レビュー取得失敗" }` を合成する。レビュー漏れの兆候として `SKIP` とは区別する。サブエージェントが自ら返した `ERROR` と親が合成した `ERROR` は、集約上は同じ扱いにする（どちらも「レビューが成立していない」）
- **旧形式応答の正規化 (ERROR)**: 応答の `findings[]` に **`severity: "Critical"` かつ `file` がメタ値文字列（`"(input missing)"` / `"(unknown)"`）** の finding が 1 件以上ある場合は、返ってきた `verdict` が `FAIL` でも `WARN` でも、親側で `verdict: "ERROR"` に読み替える。`ERROR` を持たない旧仕様のサブエージェント定義（プラグイン同梱の `agents/<name>.md` 等）は検証不能を `verdict: "FAIL"` + 検証不能 `Critical` finding で返すが、その `Critical` は件数表の「検証不能」列に数えて `Critical` 列に入れないため、正規化しないと `Critical` 列 0 件・`ERROR` 0 件で総合判定が誤って `PASS` になる
  - **メタ値は `"(input missing)"` / `"(unknown)"` の両方を対象にする**。検証不能ケースの標準形式は `file` にどちらを入れることも許容しており（後述「検証不能ケースの標準形式」）、`"(input missing)"` だけを条件にすると `"(unknown)"` を返した旧形式応答が正規化されず同じ誤 `PASS` が起きる
  - **条件を `severity: "Critical"` に限定する**のは、`"(unknown)"` が検証不能 finding 以外（ファイル特定不能な通常 finding。上記「各フィールドのルール」の `file` 参照）でも使われるため。`Warning` / `Info` は総合判定に影響しないので正規化する必要がなく、限定しないと通常 finding をレビュー不成立と誤認する

正常応答時は下記スキーマで結果が返る:

```json
{
  "agent": "<agent-name>",
  "verdict": "PASS" | "WARN" | "FAIL" | "SKIP" | "ERROR",
  "findings": [
    {
      "id": "<観点プレフィックス>-<連番>",
      "severity": "Critical" | "Warning" | "Info",
      "scope": "in-scope" | "out-of-scope",
      "file": "<path>" | null,
      "line": <num|null>,
      "message": "<line comment にそのまま貼れる 1〜2 文。指摘事実と対処策を 1 文に織り込む>"
    }
  ],
  "summary": "<1〜2 行の要約>"
}
```

各フィールドのルールは次の通り。サブエージェント間の表記揺れを抑えるため、各サブエージェント定義（プラグイン同梱の `agents/<name>.md`・プロジェクトの `.claude/agents/<name>.md` とも）で本ルールに従う。

- `id`: `<観点プレフィックス>-<連番>` 形式。観点プレフィックスは 2-3 文字の英大文字（例: `BL` = bug-logic、`CR` = coding-rules、`AR` = architecture、`ST` = storybook、`TS` = test、`DD` = doc-drift）。連番は観点ごとに独立で 1 から振る
- `file`: **通常 finding では差分内に実在するファイルパスを文字列で必ず入れる。`null` を返さない**（`null` を許すと、行にも紐づかず差分上の根拠も持たない指摘が body 地の文に素通りする経路になる。過去に PR メタへの指摘がこの経路で出ていた）。ファイル特定不能な場合はメタ値文字列 `"(input missing)"`（必須入力欠落）または `"(unknown)"`（特定不能）を入れる（`null` ではなくメタ値文字列を返すことで集約側のスキーマ判定を安定させる）。Step 8-1 に残る `file: null` の振り分けは、この規約に従わない応答が来た場合の防御であり、`null` を返してよいことを意味しない
- `line`: 該当行番号（1 始まり）。LLM が行番号を正確に特定できないとき、または行に紐づかない指摘では `null`。嘘の行番号を返さないことを優先
- `scope`: `[ISSUE_SCOPE]` の「対象外」に該当する差分への指摘なら `"out-of-scope"`、それ以外は `"in-scope"`。判定は「共通判定ルール」の Issue スコープ節に従う。`"out-of-scope"` の finding は Step 8-1 で line comment ではなく body 地の文に振り分けられる（**`severity: "Critical"` は例外で、`scope` を問わず line comment に振られる**。Step 8-1 参照）
  - **`scope` が欠損している（キーが無い / `null` / 上記 2 値以外）finding は、親側で `"in-scope"` として扱う**。`scope` を返す指示を持たないサブエージェント定義（プラグイン同梱の `agents/<name>.md` 等）でも指摘が line comment に載るようにするため。欠損を `"out-of-scope"` 相当に扱うと、クリティカル観点の指摘が丸ごと body 地の文に落ちて行に紐付かなくなる
- `message`: PR の line comment にそのまま貼れる 1〜2 文で書く。**指摘事実と対処策を message 内で完結させる**（以前の `suggestion` フィールドは廃止し、対処策は message に織り込む）。以下のルールも守る:
  - 文頭に `[severity]` ラベルを付けない（親スキルが投稿時に付ける）
  - 該当コードを引用しない（line comment は GitHub UI が自動で該当行を表示する）
  - ファイルパス・行番号を本文に書かない（line comment は該当行に紐付くため冗長）
  - 観点番号 (`AR-1` 等) を本文に書かない（id フィールドは集計用メタ情報）
  - 人間っぽい文末（「もらえると嬉しいです」「マージ前に直したいです」等）は付けない。Bot として明確な指摘文にする

`severity` の 3 段階は次の通り定義する。判定の当てはめ基準は「共通判定ルール」の「severity の判定基準」に従う（サブエージェントにも同じ基準を渡す）。

- `Critical`: マージ前に必ず直すべき問題（バグ・セキュリティ事故・データ破損のおそれ）。**PR 総合判定を `FAIL` にする唯一の要素**
- `Warning`: 直した方が良いが、ブロッカーではない（規約に明文がある違反・保守性低下）
- `Info`: 参考情報・任意改善（規約に明文の根拠を持たない提案）

`verdict` は観点ごとの判定。PR 総合判定は **`PASS` / `FAIL` / `ERROR` の 3 値**とし、以下の優先順位で決める（上から順に評価し、最初に該当した分類を採用する）。優先順位は `ERROR > FAIL > PASS`。

1. **クリティカル / 重要観点に `verdict: "ERROR"` が 1 件以上** → PR 総合判定は `ERROR`（レビューが成立していないため再実行を促す）
2. **クリティカル / 重要観点に `Critical` finding が 1 件以上** → PR 総合判定は `FAIL`（`scope` は問わない。バグ・データ破損はスコープ外でも見逃してよい問題ではない）
3. 上記いずれにも該当せず → PR 総合判定は `PASS`

**`Warning` / `Info` finding は PR 総合判定に影響させない**。マージのゲートは `Critical` のみとする。理由は次の 2 点。

- `Critical` は「バグ・データ破損・セキュリティ事故に直結する」という客観基準で判定でき、実行ごとの揺れが小さい。一方 `Warning` / `Info` の境界は判定の揺れが大きく、以前は「重要観点に `Warning` が 1 件でもあれば `WARN`」としていたため、同一コミットへの再実行で総合判定が反転していた
- `Warning` は「直した方が良いがブロッカーではない」と定義されており、総合判定を下げる根拠にならない（実運用でも `WARN` は `event: COMMENT` でマージをブロックしていなかった）

`PASS` は「指摘ゼロ」ではなく **「マージブロッカーが無い」** を意味する。`Warning` / `Info` は件数を可視化するだけで判定を下げない（body の書き方は [`references/output-format.md`](references/output-format.md) の PASS テンプレート参照）。

- 観点単位の `verdict` は `PASS` / `WARN` / `FAIL` / `SKIP` / `ERROR` の 5 値（`WARN` は「その観点に `Warning` finding がある」ことを示す表示上の値であり、PR 総合判定には影響しない）。`WARN` を廃止したのは PR 総合判定のみで、観点単位では引き続き使う
- **`scope: "out-of-scope"` の finding は、対象 Issue がスコープ外と宣言した領域への指摘であるため、`Warning` / `Info` は総合判定の集計対象から除外する**（`Critical` は上記 2 のとおり `scope` を問わず `FAIL` に効く）。除外は `scope` フィールドで行い、**サブエージェント側で severity を `Info` に落とすことで実現しない**（severity は重大度を表す軸であり、対応時期・責務範囲を表す軸ではない。丸めると「軽微だから直さなくてよい」と読み違えられる）
- スコープ外の finding は判定に効かないが消えるわけではない。body 地の文にまとめ（Step 8-1）、バックログ Issue #599 に記録して後日対応の対象にする（Step 9）。スコープ内の `Warning` も同様に Step 9 で記録する（判定に効かない指摘の追跡先を確保するため）。**ただしスコープ外の `Critical` は総合判定を `FAIL` にしてその PR で対応する対象であり、body 地の文ではなく line comment に振られる（Step 8-1）。バックログ記録の対象にもしない（Step 9）**
- 参考観点の finding と verdict は PR 総合判定に影響させない。参考観点が `Critical` finding を返した場合は観点分類の設計ミスの可能性があるため、body 地の文に「参考観点が `Critical` を返しています。観点分類の見直しが必要な可能性があります」と 1 行注記する（判定は下げない）
- `SKIP`（呼び出したが条件不該当で返ってきた）は finding 件数や verdict の集約からは **除外** する
- `verdict: "ERROR"` が 1 件以上含まれる場合は、観点テーブルの直後に「ERROR が n 件あります。再実行を推奨します」の注釈行を追加する（[`references/output-format.md`](references/output-format.md) の ERROR 注釈ルールに揃える）

#### 検証不能ケースの標準形式

サブエージェントが prompt から判定材料を取得できない場合（必須セクション欠落・空入力等）は、レビュー成立不能を示す **`verdict: "ERROR"` + `severity: "Critical"` の finding を 1 件返す**。検証不能 finding のフィールドは次の標準形式に揃える。

`verdict` を `FAIL` ではなく `ERROR` にするのは、**入力欠落はスキル側の入力組み立てのバグであって PR のコード品質の問題ではない**ため。`FAIL` にすると PR に `REQUEST_CHANGES` が飛び、作者が自分のコードの問題と誤解する。`ERROR` は「レビューが成立していない」を表す値であり、総合判定でも `FAIL` より優先される（Step 7 のマトリクス 1）ので、再実行を促す形で正しく可視化される。

| フィールド | 値 |
|---|---|
| `id` | `<観点プレフィックス>-1`（連番は 1 から） |
| `severity` | `Critical` |
| `scope` | `"in-scope"`（レビュー成立不能を示すメタ finding であり、Issue スコープの判定対象外） |
| `file` | `"(input missing)"`（必須入力欠落）または `"(unknown)"`（ファイル特定不能） |
| `line` | `null` |
| `message` | 欠落している入力名と、親スキル側の入力組み立てを修正する具体手順を 1〜2 文で書く（例: `"[PR_DIFF_FILE] が欠落しているか指定ファイルを Read できないためレビュー成立不能です。親スキル pr-auto-reviewer の Step 3 で gh pr diff を diff ファイルに保存し、[PR_DIFF_FILE] にそのパスを埋めてから再起動してください"`） |

`summary` は通常 finding と検証不能 finding を別カウントで表示する（例: `"バグ・論理ミス: 0 件 / 検証不能: 1 件"`）。検証不能 finding は `findings[]` 配列には含まれるが、`summary` の通常カウントには含めない。

検証不能 finding の `severity` は `Critical` だが、**Step 7-2 の件数表では `Critical` 列ではなく「検証不能」列に数える**。`Critical` 列に混ぜると総合判定が `FAIL`（コード品質の問題）と算出されてしまい、`ERROR`（レビュー不成立）として扱う意図と食い違う。Step 9 のバックログ記録の対象にもしない（記録対象は `Warning` のみ）。

### Step 7-2: 重複 finding を統合し、総合判定を検算する

body を組み立てる前に、次の順で機械的に処理する。**総合判定を先に決めて後から根拠を書かない**（判定と表示が食い違う原因になる）。

**0. `[PREVIOUS_FINDINGS]` と突き合わせて既出 finding を落とす**

共通判定ルールの「既出指摘の再指摘禁止」はサブエージェントへの指示だが、指示だけでは遵守が保証されない（同節は以前から存在するのに、実運用で同一観点の再指摘が 3 ラウンド以上続いた PR がある）。**全観点の finding を横断で見られるのは親スキルだけ**なので、ここで確定的に落とす。

Step 4-2 で整形した `PREVIOUS_FINDINGS` の各エントリと、全観点から返った finding を突き合わせ、次のいずれかに該当するものを `findings[]` から除外する。除外した finding は以降の件数表・総合判定・出力に一切含めない。

- **指摘カテゴリと指摘対象シンボルがともに一致する**既出エントリがある（**ファイルパス・行番号・severity の一致は問わない**。片方だけの一致では落とさない）
- 既出エントリに人間の返信が付いている（`人間の返信: あり`）

**`severity: "Critical"` は除外対象外**（マージブロッカーの取りこぼしを避けるため。ただし人間の返信が付いている場合は `Critical` も除外する）。

除外した件数は body に出さない（「n 件抑止しました」も書かない。抑止した事実の通知自体がノイズになる）。

**0-2. 対象外の指摘と禁止表現の finding を落とす**

次に該当する finding を `findings[]` から除外する。これも body に件数を出さない。

- **PR メタ情報への指摘**（PR 説明文・PR テンプレートのチェックボックス充足状況・PR タイトル・ラベル・Assignee）。Step 6 の観点テーブル注記および「対象外」節のとおり、本スキルは PR のコード差分のみを対象にする
- **共通判定ルール「観測できない事実を根拠にしない」の禁止語・禁止前置きを含む `message`**（「可能性が高い」「はず」「と思われる」「かもしれない」「懸念があります」／「影響はありませんが」「実害はありませんが」「防御的に」「念のため」「本 PR の範囲外ですが」「直接の問題ではありませんが」）。ただし具体的な入力・状態を伴う不具合シナリオが `message` 内に示されている場合は残す
- 「対象外」節に列挙した領域への指摘（pre-existing な問題・lint / type-check / test が検出する範囲・誤字脱字・ClaudeDesign 生成物）

**1. 同一箇所の重複 finding を統合する**

同一の `file`:`line` に複数観点から同趣旨の finding が来た場合は 1 件に統合する（例: 「frontend 外を相対参照している」と「パスエイリアス `@/` で書く規約から外れる」は同一問題）。統合後の severity は最も高いものを採る。統合した finding はどちらか一方の観点に帰属させ、以降の件数はすべて統合後の値で数える。

**1-2. Info を PR 全体で 5 件に絞る**

`Info` は Step 8-1 で body の折りたたみセクションに集約されるが、件数まで絞らないと 1 観点 5 件 × 最大 5 観点で 25 件が並び、折りたたんでも読まれない量になる。**統合後の `Info` が PR 全体で 5 件を超える場合、次の優先順位で 5 件に絞る**（観点ごとではなく PR 全体での上限）。

1. 根拠を具体的に示せるもの（規約原文の引用、または具体的な不具合シナリオ）
2. `scope: "in-scope"` のもの
3. diff 上の出現順（前方優先）

絞って落とした分は折りたたみセクションの末尾に `他 n 件（<カテゴリ名>）` として 1 行で集約し、観点テーブルの「指摘数」列にも数えない。

**絞って落とした `Info` も、Step 9-3 の Info 台帳（#2047）には全件記録する**。そのため、落とした finding（`file` / `line` / `scope` / `message` と観点名）を捨てずに控えておく。本文で省いた指摘を台帳にも残さないと、直さずにマージしたときにどこにも記録が残らないため。

なお、サブエージェントが自分の件数上限（1 観点 5 件。「共通判定ルール」の「finding の件数上限」）で落として `summary` の `他 n 件` にまとめた分は、中身が返ってこないため台帳にも記録できない。

**2. 観点 × severity の件数表を書き出す**

起動した観点について、`SKIP` を除いて次の表を作る（この表は body には出さない。判定を導くための内部確認用）。`Warning` / `Info` はスコープ内・スコープ外を分けて数える。**検証不能 finding は `severity` が `Critical` でも `Critical` 列ではなく「検証不能」列に数える**（レビュー不成立は `ERROR` として扱うため。上記「検証不能ケースの標準形式」参照）。

| 観点 | 重要度 | verdict | Critical | Warning(in) | Warning(out) | Info(in) | Info(out) | 検証不能 |
|---|---|---|---|---|---|---|---|---|

**3. 表から総合判定を導く**

Step 7 のマトリクスを表に当てて判定を決める。

- クリティカル / 重要観点の行に `verdict: "ERROR"` があるか → あれば `ERROR`
- 無ければ、クリティカル / 重要観点の `Critical` 列の合計が 1 以上か → 1 以上なら `FAIL`（`scope` は問わない）
- どちらでもなければ `PASS`（`Warning` / `Info` 列の値は、スコープ内・スコープ外いずれも判定に使わない）

**4. 観点テーブルの「指摘数」列を確定する**

「指摘数」列には、**その観点について実際に出力する finding の件数**（Step 8-1 で line comment 行きになるもの + body 地の文行きになるもの、統合後・検証不能 finding を除く）を入れる。サブエージェントが返した生の件数ではなく、統合・上限適用後の実出力件数と一致させる（テーブルの合計と実際のコメント数が食い違うと、対応漏れの確認ができなくなる）。

検算は次の式で行う。

```text
comments[] の件数 + body 地の文の finding 件数 + Info 折りたたみセクションの finding 件数（いずれも検証不能 finding を除く） = 指摘数列の合計
```

- **body 地の文側の件数からも検証不能 finding を除く**。検証不能 finding は `file` がメタ値のため Step 8-1 で必ず body 地の文行きになるが、指摘数列には数えないため（上記および「検証不能ケースの標準形式」参照）、除外しないと検証不能 1 件の `ERROR` ケースで検算が必ず不一致になる
- **検算が合わない場合、地の文側に finding 由来でない記述が混入していないかを確認し、混入していれば削除する**（Step 8-4 の「body に書ける内容は次の 3 つに限る」を参照）。検算は、観点テーブル外の指摘が body に紛れ込んでいないことの検知器を兼ねる
- 検証不能 finding の件数は Step 7-2 の 2 の件数表の「検証不能」列だけで管理し、この検算式には登場させない

### Step 8: PR レビューとして投稿する

旧版（issue comment による集約投稿）から **reviews API による投稿** に移行している。Step 7 の集約結果から「review body（要約 markdown）」と「line comments[]（行ごとの指摘）」を組み立て、`POST /repos/:owner/:repo/pulls/:n/reviews` に 1 回で投げる。

#### 8-1. line を pre-validate する

reviews API は `comments[]` のうち 1 件でも `line` が diff の hunk 外を指していると review 全体が 422 で失敗する（個別 POST と違ってアトミック）。pre-validate して invalid な finding は body 地の文側に逃がす。

Step 3 で保存した `$DIFF_FILE` を Read した内容から、各ファイルの hunk 範囲（RIGHT 側、つまり新ファイル側の追加行 + context 行の行番号集合）を計算する。

```text
diff --git a/path/to/file.ts b/path/to/file.ts
@@ -10,5 +12,7 @@ ...
```

の `@@ -a,b +c,d @@` から、新ファイル側の有効行範囲は `c` 〜 `c+d-1`。`d` 省略時は 1。複数 hunk あればそれぞれ union する。

各 finding を以下に振り分ける。**判定は上から順に行い、最初に該当した振り分け先を採用する**。

- **Info 折りたたみセクション行き**: **`severity: "Info"`（`scope` / `file` / `line` を問わない）**。`Info` は総合判定に効かず（Step 7）、バックログ Issue #599 にも記録しない（Info 台帳 #2047 に記録する。Step 9-3）。それを line comment として投稿すると PR 上で 1 件ずつ潰す対象に見え、レビューの往復だけが増えるため、body の折りたたみセクション（[`references/output-format.md`](references/output-format.md) の「参考指摘（Info）」）に集約する。**スコープ外の `Info` もこちらに入れる**（「本 PR のスコープ外」セクションには入れない）
- **line comment 行き**: `severity` が **`Critical` または `Warning`** で、次のいずれかを満たすもの。いずれも `file` が valid なパス（diff に含まれる）かつ `line` が当該ファイルの hunk 範囲内であることが前提
  - `scope` が `"in-scope"`（欠損時も `"in-scope"` として扱う。Step 7「各フィールドのルール」参照）
  - **`severity: "Critical"`（`scope` を問わない）**
- **body 地の文行き**: 上記以外。具体的には次のいずれか
  - `scope: "out-of-scope"` **かつ `severity: "Warning"`**（Issue がスコープ外と宣言した領域への指摘。行に貼るとレビュー対象の焦点がぼやけるため、地の文にまとめる）。**`scope` の欠損をここに落とさない**
  - `file: null` / `line: null` / メタ値 `(input missing)` / `(unknown)`
  - `file` が valid だが `line` が hunk 外 / `file` 自体が PR の差分に含まれない

**`Critical` を `scope` を問わず line comment 行きにする**のは、スコープ外の `Critical` が `scope` だけで body 地の文に振られると、総合判定 `FAIL`・`event: REQUEST_CHANGES` になりながら「本 PR での対応は不要」と書かれたスコープ外セクション（[`references/output-format.md`](references/output-format.md)）に載り、行にも紐付かず、バックログ記録（`Warning` のみ対象。Step 9）にも残らないため。`Critical` は `scope` を問わずその PR で対応する対象（Step 7 のマトリクス 2）なので、行に紐付けて可視化する。`file` / `line` が valid でない `Critical` は、この例外の前提を満たさないため従来どおり body 地の文行きになる。

#### 8-2. event を決定する

PR 総合判定（Step 7）から reviews API の `event` を決める。

| PR 総合判定 | `event` |
|---|---|
| `PASS` | `COMMENT` |
| `FAIL` | `REQUEST_CHANGES`（下記フォールバック条件に該当する場合は `COMMENT`） |
| `ERROR` | `COMMENT` |

**`APPROVE` は使用しない**。AI が PR 承認するのは事故の元（レビュアーが「自動レビューが通った＝マージ OK」を承認の代わりに使う運用を防ぐ）。

**投稿トークンが PR 作者と同一の場合は `REQUEST_CHANGES` も `APPROVE` も GitHub 制約で 422 になる**（自分の PR に変更要求・承認はできない）。セルフレビューや、CI が PR 作者と同じトークンで動く構成がこれに該当する。この場合は `FAIL` でも `event` を `COMMENT` にフォールバックする。

```bash
PR_AUTHOR=$(gh pr view "$pr_number" --repo "$REPO" --json author --jq '.author.login')
TOKEN_USER=$(gh api user --jq '.login')
if [ -z "$PR_AUTHOR" ] || [ -z "$TOKEN_USER" ]; then
  echo "[pr-auto-reviewer] PR 作者または投稿トークンのユーザー取得に失敗しました。安全側として self-review 扱いにします。" >&2
  echo "SELF_REVIEW=true"
elif [ "$PR_AUTHOR" = "$TOKEN_USER" ]; then
  echo "SELF_REVIEW=true"
else
  echo "SELF_REVIEW=false"
fi
```

- この bash は判定結果を標準出力に `SELF_REVIEW=true` / `SELF_REVIEW=false` として出す。スキルはこの出力を読んで `event` を決める。`true` なら総合判定が FAIL でも `event` を `COMMENT` に、`false` なら 8-2 冒頭の表どおり（FAIL→`REQUEST_CHANGES`、それ以外→`COMMENT`）にして、8-5 で組み立てる review JSON の `event` フィールドに入れる
- `PR_AUTHOR` / `TOKEN_USER` は空チェックを必ず通す。`gh` 失敗で両方空になると `空 == 空` で self-review と誤判定するため、空を検出したら明示ログを出して安全側（`SELF_REVIEW=true` → `COMMENT`）に倒す。`COMMENT` はどの PR でも 422 にならないため、判定不能時のフォールバック先として安全
- フォールバックした場合（`SELF_REVIEW=true` かつ総合判定 FAIL）は、body 冒頭の判定行直後に「総合判定は FAIL ですが、投稿トークンと PR 作者が同一のため event は COMMENT で投稿しています」の注記を 1 行入れる

#### 8-3. line comment 本文を組み立てる

8-1 で「line comment 行き」に振り分けた finding について、`comments[]` の各要素を以下で作る。

```json
{
  "path": "<finding.file>",
  "line": <finding.line>,
  "side": "RIGHT",
  "body": "[<severity>] <finding.message>"
}
```

- `body` は `[Critical] ...` / `[Warning] ...` / `[Info] ...` の prefix を親側で付け、その後に `finding.message`（subagent が返した 1〜2 文）を続ける
- `side` は常に `"RIGHT"`（新ファイル側）。本スキルは削除行への指摘はサポートしない
- 複数行範囲（`start_line` + `line`）はサポートしない。subagent は単一 `line` のみを返す前提

#### 8-4. body を組み立てる

[`references/output-format.md`](references/output-format.md) のテンプレートで markdown を組み立てる（この Step に到達した時点で `references/output-format.md` を Read する）。8-1 で「body 地の文行き」に振り分けた finding は、body 末尾の地の文セクションに含める。

**body に書ける内容は次の 3 つに限る（閉じたリスト）**。これ以外を書かない。

1. 8-1 で「body 地の文行き」に振り分けた finding
2. 8-1 で「Info 折りたたみセクション行き」に振り分けた finding
3. `references/output-format.md` が定義する定型行（判定行・観点テーブル・ERROR 注釈・self-review フォールバック注記・バックログ記録件数行・Info 台帳の記録件数行・参考観点 `Critical` 注記・フッター）

**親スキルが独自の観察・所感・PR 運用上の助言を地の文に書き足さない**。サブエージェントの finding を経由しない指摘は、観点テーブルにも件数表にも現れず、Step 7-2 の検算も通らないまま PR に出る（過去に PR 本文の記述漏れをこの経路で指摘した実例がある）。書きたい内容がある場合、正しい経路は対応する観点の finding として返させることであり、観点テーブルに無い観点の指摘は出さない。

**この Step より前に Step 9-1（バックログ記録対象の確定）と Step 9-3（Info 台帳の記録対象の確定）を実行し、確定した記録件数の行をそれぞれ地の文と Info 折りたたみセクションに含める**。投稿済みの review body は後から更新できないため、Step 8-5 の POST 後に確定する情報は body に載せられない（記録の POST 自体は Step 9-2 で行う）。

#### 8-5. review を POST する

`commit_id` は **Step 3 で diff と同時に取得した `COMMIT_SHA` に固定** する。ここで最新 commit を取り直さない（line comment の行位置は Step 3 の diff から計算しているため、別 commit に付け替えると行位置がズレて 422 / 誤った行に付く。Step 3 の注記参照）。

POST が失敗したらリトライせず即 abort する。`commit_id` は Step 3 の commit に固定しているので、同じ payload を再送しても結果は変わらないため。作者が Step 3〜Step 8 の間に新しい commit を push していた場合（push レース）は、Step 3 で取った diff 自体が古く、`commit_id` だけ差し替えても行位置が合わない。その場合は Step 2 からスキルを再実行する。失敗時は `gh api` のレスポンスを stderr に出してスキルをエラー終了させる（CI 側で fail として可視化）。POST の成否は実コードで捕捉し、擬似コメントで済ませない。

```bash
REPO=$(gh repo view --json nameWithOwner -q .nameWithOwner)
# pr_number はこのブロック冒頭で対象 PR 番号を代入する。
# COMMIT_SHA は Step 3 で取得した値を実値で代入する（シェル変数はブロック間で持ち越されないため）。例: COMMIT_SHA=abc123...

REVIEW_JSON="/tmp/pr-auto-review-${pr_number}-review.json"
RESP="/tmp/pr-auto-review-${pr_number}-resp.json"
# Step 8-1〜8-4 で構築した内容を JSON ファイルに Write ツールで書き出す（commit_id に上記 $COMMIT_SHA を入れる）。
# 構造: { "commit_id": "<Step 3 の COMMIT_SHA>", "event": "<COMMENT|REQUEST_CHANGES>", "body": "<markdown>", "comments": [...] }

if ! gh api --method POST \
  -H "Accept: application/vnd.github+json" \
  -H "X-GitHub-Api-Version: 2022-11-28" \
  "/repos/$REPO/pulls/$pr_number/reviews" \
  --input "$REVIEW_JSON" > "$RESP" 2>&1; then
  cat "$RESP" >&2
  echo "[pr-auto-reviewer] reviews API への POST に失敗しました。abort します。作者が新しい commit を push した直後など（push レース）は、Step 2 からスキルを再実行してください。" >&2
  exit 1
fi
```

- `gh api` は HTTP ステータス >= 400 のとき非ゼロ終了するため、`if ! gh api ...` で失敗を検知できる。失敗時はレスポンス本文を stderr に出して `exit 1` で abort する（CI 側で fail として可視化される）
- リトライはしない。`commit_id` を Step 3 の commit に固定している以上、同じ payload の再送は同じ結果になる。push レースで diff が古くなったケースは Step 2 からの再実行で対応する

### Step 9: 未対応の指摘を記録する（Warning はバックログ Issue #599、Info は Info 台帳 #2047）

本 Step は「記録対象の確定」と「コメントの POST」に分けて実行する。**確定（9-1 = Warning、9-3 = Info）は Step 8-4 の body 組み立てより前に、POST（9-2 = Warning、9-4 = Info）は Step 8-5 の POST が成功した後に限り実行する**。

分割する理由は次の 2 点で、順序を入れ替えると片方が成立しない。Warning・Info のどちらにも当てはまる。

- 記録件数とスキップ通知は review body に載せる必要があるが、**本スキルは投稿済みの review body を更新する手段を持たない**（`PUT /pulls/:n/reviews/:id` は使わない）。したがって body に書く内容は Step 8-5 の POST より前に確定していなければならない
- 一方でコメントの追記自体を POST より前に行うと、review の POST が失敗したとき「PR 上に無い指摘だけが記録先に残る」状態になる

`Warning` は PR 総合判定に効かないため、記録しなければ「初回の line comment に 1 回出るだけで、修正 push で outdated になって折り畳まれ、マージ後は追えない」状態になる。本 Step は `Warning` を追跡可能な形で残す。`Info` は body の折りたたみに載るだけなので、直さずにマージするとどこにも記録が残らない。本 Step は `Info` も、直さずにマージされた記録として残す。

**記録先**: 次の 2 つの常設 Issue へ **コメントを追記する**。どちらも Issue 本文は書き換えない（本文 PATCH は全文置換になり、既存のチェック状態を取り落とす事故が起きるため）。

| 記録先 | 記録するもの | 役割 |
|---|---|---|
| バックログ Issue **`#599`**（`[環境整備] レビュー指摘バックログ（pr-auto-reviewer 検出の未対応 Warning）`） | `Warning` | やることリスト。対応したら行を消す |
| Info 台帳 **`#2047`**（`[環境整備] レビュー参考指摘台帳（自動レビューの Info）`） | `Info` | 記録。直さずにマージされた提案を残す |

**記録対象**: `scope` は問わない。

| 対象 | 記録先・理由 |
|---|---|
| `scope: "out-of-scope"` の `Warning` | #599（9-1・9-2）。対象 Issue が対象外と宣言した領域。その PR で対応する義務はないが指摘は残る |
| `scope: "in-scope"` の `Warning` | #599（9-1・9-2）。その PR で対応すべきだがレビュー時点で残っていた指摘。**記録しないと追跡先が無くなる** |
| `Info` | #599 には記録しない（(a) 規約原文も (b) 不具合シナリオも示せない任意改善であり、やることリストに積む宿題ではない）。Info 台帳 #2047 に全件記録する（9-3・9-4）。Step 7-2 の 1-2 で本文から省いた分も含む |
| `Critical` | 記録しない（`scope` を問わず PR 総合判定 `FAIL` になり、その PR で対応するため） |

`Warning` が 0 件なら 9-1 / 9-2 とも実行しない（body に件数行も出さない）。`Info` は、今回の `Info` が 0 件で、かつこの PR の過去の review 本文にも Info 折りたたみが無い場合だけ 9-3 / 9-4 とも実行しない（過去の本文に `Info` があれば、台帳への記録漏れを拾い直すために 9-3 を実行する。9-3 の対象を参照）。

#### 9-1. 記録対象を確定する（Step 8-4 より前に実行）

1. バックログ Issue の既存コメントを取得する

```bash
REPO=$(gh repo view --json nameWithOwner -q .nameWithOwner)
BACKLOG_ISSUE=599
gh api --paginate "/repos/$REPO/issues/$BACKLOG_ISSUE/comments?per_page=100" --jq '.[] | {id, body}'
```

- **`--paginate` で全ページを取る**（Step 4-2 と同じ理由。1 ページだけだと、コメントが 100 件を超えたあとの記録と突き合わせられず、重複の除外が効かなくなる）

- 取得に失敗した場合（Issue が存在しない・権限が無い等）は 9-2 を実行しないと決め、body 地の文に「バックログ Issue #599 にアクセスできないため記録をスキップしました」と 1 行加える（この判定を Step 8-4 より前に行うのが 9-1 を先に実行する目的）。**Issue の新規作成はしない**

2. 既存コメント本文と突き合わせ、**同一 PR 番号かつ同一 `path`:`line` のエントリが既にあるものは記録対象から外す**（スキルの再実行で重複させない）

- **除外の結果、残件数が 0 件になった場合は 9-2 を実行せず、body の記録件数行（下記 4）も出さない**。除外前の `Warning` 件数だけを見て実行を決めると、既に全件記録済みの再実行で見出しだけの空コメントがバックログ Issue に毎回追記される。実行の判定は必ず除外後の残件数で行う（Step 9 冒頭の「`Warning` が 0 件なら 9-1 / 9-2 とも実行しない」と同じ扱いにする）

3. 残った finding を 1 つのコメント本文にまとめ、`/tmp` に書き出す

```markdown
### PR #<pr_number>（Issue #<Issue番号>）

- [ ] `<path>:<line>` (Warning / スコープ外) — <finding.message>
- [ ] `<path>:<line>` (Warning / スコープ内・未対応) — <finding.message>
```

- `scope` を `スコープ外` / `スコープ内・未対応` として明記する（後日どちらを優先するか判断できるようにするため）
- `line` が `null` の finding は `` `<path>` `` のみ書く（`:null` と書かない）
- Issue 番号は `[ISSUE_SCOPE]` の抽出元 Issue の番号。紐づく Issue が 0 件なら `（関連 Issue なし）` と書く
- `finding.message` は line comment に使ったものと同じ文をそのまま使う

4. 記録件数を確定し、Step 8-4 で組み立てる body 地の文に 1 行で載せる（文言は [`references/output-format.md`](references/output-format.md) の「行に紐付かない finding」セクションに揃える）。**この時点では POST 前なので完了形で書かない**。件数は 2 の除外後の残件数であり、**0 件ならこの行自体を出さない**

```text
未対応の Warning n 件をバックログ Issue #599 に記録します（スコープ内 x 件 / スコープ外 y 件）。
```

#### 9-2. コメントを POST する（Step 8-5 の POST 成功後に実行）

**9-1 の 2 の除外後に記録対象が 1 件以上あり、かつ** Step 8-5 の review POST が成功した場合のみ、9-1 の 3 で書き出した本文を追記する。記録対象が 0 件の場合、または POST が失敗して abort した場合は本 Step を実行しない。

```bash
REPO=$(gh repo view --json nameWithOwner -q .nameWithOwner)
BACKLOG_ISSUE=599
# pr_number はこのブロック冒頭で対象 PR 番号を代入する。
BACKLOG_BODY="/tmp/pr-auto-review-${pr_number}-backlog.md"
# 9-1 の 3 の markdown を Write ツールで $BACKLOG_BODY に書き出しておく（9-1 の時点で書き出し済み）。

if ! gh api -X POST "/repos/$REPO/issues/$BACKLOG_ISSUE/comments" -F "body=@$BACKLOG_BODY"; then
  echo "[pr-auto-reviewer] バックログ Issue #$BACKLOG_ISSUE へのコメント追記に失敗しました。レビュー投稿自体は成功しています。" >&2
fi
```

- **`-F` を使う**（`-F key=@file` はファイル内容を値として送る）。`-f` では `@` が展開されずリテラル文字列 `@/tmp/...` が本文として投稿されてしまう
- 失敗してもスキルをエラー終了させない（レビュー投稿は既に成功しており、記録の失敗で全体を失敗扱いにする必要はない）。**この時点では review body を更新できないため、body には 9-1 の 4 で書いた記録件数の行がそのまま残る**。失敗は stderr のログと実行者への報告で伝える。次回実行時に 9-1 の重複判定で同じ finding が再び記録対象に上がるため、記録自体はそこで回復する

#### 9-3. Info 台帳の記録対象を確定する（Step 8-4 より前に実行）

**対象**: 次の 2 つを合わせたもの。`scope` は問わない。

- Step 7-2 の 0（既出の除外）・0-2（対象外の除外）・1（重複の統合）を通ったあとの全 `Info`。**1-2 で 5 件を超えて本文から省いた `Info` も含める**
- **この PR に本スキルが過去に投稿した review 本文の「参考指摘（Info）」折りたたみに載っている `Info`**。Step 4-2 で取得した review の `body` から、箇条書きを全文で読み取る（`[PREVIOUS_FINDINGS]` は本文を 200 字で切っているので使わない）。過去の本文に載った `Info` は今回の実行で Step 7-2 の 0 により既出として外れるため、これを含めないと、前回の 9-4 が失敗したときに台帳へ記録し直す機会がなくなる。台帳に記録済みのものは下記 2 で外れるので、二重には記録しない
  - 過去の本文の箇条書きには `scope` が残っていないため、`スコープ内` として書く

1. Info 台帳の既存コメントを全件取得する

```bash
REPO=$(gh repo view --json nameWithOwner -q .nameWithOwner)
LEDGER_ISSUE=2047
gh api --paginate "/repos/$REPO/issues/$LEDGER_ISSUE/comments?per_page=100" --jq '.[] | {id, body}'
```

- **`--paginate` は必須**。台帳は Info を全件積むため、すぐにコメントが 100 件を超える。1 ページだけだと重複の除外が効かなくなる
- 取得に失敗した場合（Issue が存在しない・権限が無い等）は 9-4 を実行しないと決め、Info 折りたたみセクションの末尾に `Info 台帳 Issue #2047 にアクセスできないため記録をスキップしました。` と 1 行書く。**Issue の新規作成はしない**

2. 既存コメント本文と突き合わせ、すでに記録済みのものを記録対象から外す（スキルの再実行で重複させない）

- `file` が valid で `line` がある `Info`: **同一 PR 番号かつ同一 `path`:`line`** のエントリがあれば外す（9-1 と同じルール）
- `file` が valid で `line` が `null` の `Info`: **同一 PR 番号・同一 `path`・同一 `message`** のエントリがあれば外す（`path` だけで照合すると、同じファイルへの別の指摘まで記録済みと判定されて台帳に残らないため）
- ファイルに紐づかない `Info`（`file` が `null` / `"(unknown)"`）: **同一 PR 番号・同一観点名・同一 `message`** のエントリがあれば外す
- **除外の結果、残件数が 0 件になった場合は 9-4 を実行せず、件数行（下記 4）も出さない**（9-1 の 2 と同じ理由）

3. 残った finding を 1 つのコメント本文にまとめ、`/tmp` に書き出す

```markdown
### PR #<pr_number>（Issue #<Issue番号>）

- `<path>:<line>` (Info / スコープ内) — <finding.message>
- `<path>:<line>` (Info / スコープ外・本文では省略) — <finding.message>
```

- 行頭にチェックボックス（`- [ ]`）を付けない。台帳は「やること」ではなく「記録」なので、チェックされない行が積み上がるのを避ける
- `scope` を `スコープ内` / `スコープ外` と書く。Step 7-2 の 1-2 で本文から省いたものには `・本文では省略` を付ける
- `line` が `null` の finding は `` `<path>` `` のみ書く（`:null` と書かない）
- ファイルに紐づかない finding（`file` が `null` / `"(unknown)"`）は `` `(<観点名>)` `` と書く（観点名は Step 6 の観点テーブルの「観点」列の文字列）
- Issue 番号は `[ISSUE_SCOPE]` の抽出元 Issue の番号。紐づく Issue が 0 件なら `（関連 Issue なし）` と書く
- `finding.message` は Info 折りたたみセクションに使ったものと同じ文をそのまま使う

4. 記録件数を確定し、Step 8-4 で組み立てる Info 折りたたみセクションの末尾に 1 行で載せる（今回の `Info` が 0 件で折りたたみセクションを出さない場合は、body 地の文の末尾に書く）（文言は [`references/output-format.md`](references/output-format.md) の「参考指摘（Info）」セクションに揃える）。**この時点では POST 前なので完了形で書かない**。件数は 2 の除外後の残件数であり、**0 件ならこの行自体を出さない**

```text
Info n 件を台帳 Issue #2047 に記録します（うち本文で省略 k 件）。
```

- `k` が 0 なら括弧ごと書かない

#### 9-4. Info 台帳にコメントを POST する（Step 8-5 の POST 成功後、9-2 の後に実行）

**9-3 の 2 の除外後に記録対象が 1 件以上あり、かつ** Step 8-5 の review POST が成功した場合のみ、9-3 の 3 で書き出した本文を追記する。記録対象が 0 件の場合、9-3 で台帳にアクセスできなかった場合、または POST が失敗して abort した場合は本 Step を実行しない。

```bash
REPO=$(gh repo view --json nameWithOwner -q .nameWithOwner)
LEDGER_ISSUE=2047
# pr_number はこのブロック冒頭で対象 PR 番号を代入する。
LEDGER_BODY="/tmp/pr-auto-review-${pr_number}-info-ledger.md"
# 9-3 の 3 の markdown を Write ツールで $LEDGER_BODY に書き出しておく（9-3 の時点で書き出し済み）。

if ! gh api -X POST "/repos/$REPO/issues/$LEDGER_ISSUE/comments" -F "body=@$LEDGER_BODY"; then
  echo "[pr-auto-reviewer] Info 台帳 Issue #$LEDGER_ISSUE へのコメント追記に失敗しました。レビュー投稿自体は成功しています。" >&2
fi
```

- `-F` を使う理由・失敗時にエラー終了させない理由は 9-2 と同じ
- 失敗しても記録は次回実行で回復する。ただし仕組みは 9-2 と違う。本文に載せた `Info` は次回の Step 7-2 の 0 で既出として外れるため、9-3 の対象の 2 つ目（過去の review 本文の折りたたみ）から拾い直されて記録される。1-2 で本文から省いた `Info` は既出扱いにならないため、次回もサブエージェントから返り、通常どおり記録される

この方式はワーキングツリーを変更しないため、他人の PR をレビューする場合（対象ブランチをチェックアウトしていない場合）や CI からの実行でも同じように機能する。

一時ファイル（`/tmp/pr-auto-review-*.json` 等）の明示的な削除は行わない。`/tmp` 配下なので OS が定期的に回収するうえ、`rm` は本スキルの allowed-tools に無く、自動実行時に確認プロンプトで停止する（CI など非対話モードでは deny されて最終ステップが失敗扱いになる）ため。

出力フォーマット（PASS / FAIL / ERROR の body テンプレート・観点テーブル・line comment 本文等）・観点の重要度・判定基準の詳細は [`references/output-format.md`](references/output-format.md) を参照する。

## 対象外

- 既存コードの pre-existing な問題（差分レビュー範囲外）
- コンパイルエラー・型エラー・フォーマット違反（`lint` / `type-check` / `test` の CI で検出されるため重複しない）
- 誤字脱字・好みレベルの指摘
- ClaudeDesign 生成物・design-handoff 由来のパス
- PR 説明文・PR テンプレートのチェックボックス充足状況・PR タイトル・ラベル・Assignee（テンプレートのチェックボックスは該当時・実施時のみチェックする条件付き項目であり、未チェックが正しい状態でありうる。Step 6 の観点テーブル注記を参照）

## サブエージェントの追加・修正

新しい観点のサブエージェントを追加・修正する際の frontmatter・命名の標準は [`references/subagent-authoring-guide.md`](references/subagent-authoring-guide.md) を参照する（通常のレビュー実行では不要）。

## サブエージェントへ渡す入力

Agent ツール呼び出し時、`prompt` 引数に次のテンプレートを埋めて渡す。サブエージェントはこれを前提として評価する。

```
pr_number: <番号>
repo: <owner/repo>

[PR_META]
<Step 2 で取得した JSON から `body` を除いたもの（`title` / `author` / `baseRefName` / `headRefName` / `files` / `additions` / `deletions`）を貼る。**`body`（PR 説明文）は貼らない**。本セクションは差分の意図を理解するための参考情報であり、判定対象ではない>

[PR_DIFF_FILE]
<Step 3 で保存した diff ファイルの絶対パスを 1 行で書く（内容は貼らない）。diff を渡さない観点がある場合はセクションごと省略する（現時点の観点テーブルには該当する観点はない）>

[ISSUES]
<Step 4 で取得した Issue ごとの title + body を順に貼る>

[ISSUE_SCOPE]
対象: <Step 4 で抽出した対象領域。読み取れない場合は「（判定不能。全差分をスコープ内として扱う）」>
対象外: <Step 4 で抽出した対象外領域。宣言が無ければ「（なし）」>

[PREVIOUS_FINDINGS]
<Step 4-2 で整形した既存指摘を 1 行 1 件で列挙する。初回実行時は「（前回レビューなし）」と書く。セクションごと省略しない>

[PROJECT_RULES_FILES]
<Step 6 の観点テーブル「渡すファイル」列に従い、この観点に渡す規約ファイルの絶対パスを 1 行 1 パスで列挙する。渡すファイルが無い観点（doc-drift）はセクションごと省略する>

[EXCLUDED_PATHS]
<Step 3「レビュー対象外パス」のうち、この観点に適用するパスパターンを 1 行 1 パターンで列挙する（全観点: `.design-sync/`, `frontend/.ds-build/`。doc-drift はこれに加えて `docs/designs/pages/*/elements.md`）。diff を渡さない観点がある場合はセクションごと省略する>

[COMMON_RULES]
<本スキル「共通判定ルール」節の全文をそのまま貼る。要約・省略しない>
```

サブエージェントは判定を始める前に、まず `[PR_DIFF_FILE]` と `[PROJECT_RULES_FILES]` に列挙されたファイルを Read する。**列挙されていないファイルは Read しない**（Read の対象はツール権限ではパス単位で縛れないため、この指示が実効的な制限になる。[`references/subagent-authoring-guide.md`](references/subagent-authoring-guide.md) 参照）。

`[EXCLUDED_PATHS]` に列挙されたパスパターンに該当する差分（`diff --git a/<path> b/<path>` 単位）は **判定対象から完全に除外する**。該当ファイルの差分は読み飛ばし、そこに対する finding を一切生成しない（ClaudeDesign 生成物・design-handoff 由来の対象外パスであり、レビューしないことが正）。この指示はサブエージェントへ渡す prompt に必ず含める。除外の結果、この観点で残る判定対象差分が 0 件になった場合は `verdict: "SKIP"` を返す。

各ファイルは **必ず全文を Read する。省略・要約・部分読みをしない**。Read は大きいファイルを `PARTIAL view`（先頭ページのみ）で返すことがあるため、その通知が出たら `offset` / `limit` を進めて末尾まで読み切る。diff の hunk メタ行（`@@ -a,b +c,d @@`）はファイル末尾近くにも現れ、読み落とすと finding の `line` が特定できなくなる。サブエージェントへ渡す prompt にもこの全文読込の指示を必ず含める。

## 共通判定ルール

全観点に共通する判定ルール。**この節の全文を各サブエージェントの prompt の `[COMMON_RULES]` にそのまま貼る**（観点定義ファイル側ではなくここに一元化する。プラグイン同梱の観点にも同じルールを効かせるため）。観点定義に書かれた個別ルールと矛盾する場合は本節が優先する。

### severity の判定基準

観点定義のカテゴリ表にある「想定 severity」は初期目安であり、最終的な severity は次の基準で決める。

| severity | 条件 |
|---|---|
| `Critical` | 実行時クラッシュ・データ破損・セキュリティ事故・監査ログの破壊・回復不能なバグに直結する。または観点定義が `Critical` カテゴリとして明示的に列挙している違反に該当する |
| `Warning` | 次のいずれかを満たす。**(a) 規約に明文の禁止・必須の記述があり、その原文を `message` に引用できる** / **(b) 具体的な不具合シナリオ（どの入力・状態でどう壊れるか）を `message` 内で 1 文で示せる** |
| `Info` | (a) も (b) も示せない改善提案。「〜した方が良い」「〜を検討してください」で終わる指摘は必ず `Info` |

`Warning` の条件を 2 つ用意しているのは、**規約ファイルを渡されない観点（`bug-logic` / `doc-drift`）が (a) を満たせず、`Critical` か `Info` の二択になってしまうのを避けるため**。規約が渡される観点は (a) を第一の根拠とし、(a) が無い場合に (b) を使う。

**迷った場合は `Info` に倒す**。`Warning` / `Info` は PR 総合判定に影響しないが、`Warning` を濫発すると実行ごとに指摘の重みが揺れて、同一コミットへの再実行で結果が変わる。`Critical` は「バグ・データ破損・セキュリティ事故に直結するか」で判定し、規約違反であることだけを理由に `Critical` にしない。

### 観測できない事実を根拠にしない

サブエージェントの `tools` は `Read` のみで、`Grep` / `Glob` / `Bash` を持たない（[`references/subagent-authoring-guide.md`](references/subagent-authoring-guide.md)）。観測できるのは **`[PR_DIFF_FILE]` の差分全文と `[PROJECT_RULES_FILES]` に列挙された規約ファイルの中身だけ**であり、リポジトリ内の他ファイルの存在・内容・利用箇所は一切観測できない。

- 差分と規約ファイルに現れていない事実を根拠にした finding を返さない。具体的には次を禁止する。
  - 「既存に同等の hook / 共通コンポーネント / ユーティリティが存在する（はず・可能性が高い）」— 差分内に既存側の定義が含まれていない限り断定できない
  - 「他のページ・他の画面でも使われている（はず）」— 差分外の参照は観測できない
  - 「既存実装ではこうなっている（と思われる）」— 差分の context 行に現れていない限り観測できない
- 次の語を `message` に含む finding を返さない: **「可能性が高い」「はず」「と思われる」「かもしれない」「懸念があります」**（具体的な入力・状態を伴う不具合シナリオを示せる場合を除く）
- 次の前置きで始まる finding を返さない: **「影響はありませんが」「実害はありませんが」「防御的に」「念のため」「本 PR の範囲外ですが」「直接の問題ではありませんが」**。いずれも実害を断定できていない指摘であり、`Warning` の条件 (b)（具体的な不具合シナリオを 1 文で示せる）を満たさない。**該当する場合は severity を下げるのではなく finding 自体を返さない**
- 差分に現れていない既存コードを参照しなければ成立しない指摘は、判定材料が無い以上「指摘しない」が正しい。人間レビュアーの責務として残す

### finding の件数上限

- 1 観点が返す通常 finding は **最大 5 件**。検証不能 finding はこの上限の対象外（常に返す）
- 上限を超えた分は `findings[]` に含めず、`summary` の末尾に `他 n 件（<カテゴリ名>）` として集約する
- 優先順位は次の順で決める
  1. `severity` の高い順（`Critical` → `Warning` → `Info`）
  2. 根拠を具体的に示せるもの（`Warning` の条件 (a) 規約原文の引用、または (b) 不具合シナリオ）
  3. diff 上の出現順（前方優先）
- 同一原因が複数箇所に展開しているだけなら 1 件にまとめ、代表行を `line` に入れて他の該当箇所は `message` 内に列挙する。**同一ファイル内に限らず、ファイルをまたぐ場合もまとめる**
- **同一観点において、同一カテゴリの finding は 1 つの PR につき最大 1 件**とする（`[PREVIOUS_FINDINGS]` に含まれる過去ラウンドの分も数に入れる）。カテゴリ表の同じ行に該当する指摘が複数箇所で成立する場合も代表 1 件に絞り、他の該当箇所は `message` 内に列挙する。同一カテゴリの指摘が 1 PR に何件も並ぶと、1 件直すたびに残りが再検出されてラウンドが伸びる

### 既出指摘の再指摘禁止

`[PREVIOUS_FINDINGS]` は、同一 PR に対して過去に投稿された自動レビューの指摘と、それに対する人間の返信の有無を示す。同一 PR への再実行で同じ議論を蒸し返さないため、次を守る。

- **既出判定は「同一箇所か」ではなく「同一趣旨か」で行う**。趣旨の同一性は次の 2 つが**ともに**一致するかで判定する。
  1. **指摘カテゴリ**（観点定義のカテゴリ表の行。例: 「重複・共通化漏れ」「コロケーション配置違反」「マジックナンバー未定数化」）
  2. **指摘対象の実体**（関数名・コンポーネント名・型名・定数名・SCSS クラス名などのシンボル、またはその処理内容）

  **ファイルパス・行番号は照合キーに含めない**。前回の指摘に対する修正としてコードが別ファイル・別ディレクトリへ移動している場合も、上記 2 つが一致するなら既出であり、`Warning` / `Info` は再指摘しない（`findings[]` に含めない）。移動先の新しいパスで「同じ問題が新たに発生した」と解釈しない
- **既出の finding と趣旨が同一なら、severity を上げて再指摘してはならない**（`Info` → `Warning`、`Warning` → `Critical` のいずれも禁止）。severity は初回指摘時の値で確定し、以降のラウンドで再評価しない。「severity が違うから別の finding である」という解釈をしない
- **前回の指摘の解決手段として導入されたコード**（共通化先の新規ファイル、移動先のディレクトリ、抽出した hook・ユーティリティ等）に対して、**同じカテゴリの指摘を新たに出さない**。修正の途中経過を追いかける指摘はレビューの往復を伸ばすだけで、共通化先の置き場所が適切かどうかの判断は人間レビュアーの責務
- **人間の返信が付いている箇所（`人間の返信: あり`）は、severity を問わず再指摘しない**。合意または却下の判断が済んでおり、レビューの役割は終わっている
- 例外: `Critical` は未修正であれば毎回返す（マージブロッカーの取りこぼしを避けるため）。ただし人間の返信が付いている場合は上記のとおり再指摘しない
- ここで言う「未修正」は、**現在の差分（`[PR_DIFF_FILE]`）を見て今も同じ問題が成立している**ことを指す（前回の指摘文だけを見て判断しない）。差分が直っていれば finding にならないため、通常は自然に消える
- `[PREVIOUS_FINDINGS]` が `（前回レビューなし）` の場合は本節の制約は無く、通常どおり判定する

再指摘を止めても指摘が消えるわけではない。`Warning` は親スキルの Step 9 でバックログ Issue #599 に記録され、そこが追跡先になる（`scope` を問わず記録する）。この節は「同じ指摘を PR 上で何度も投稿しない」ためのルールであり、「指摘を無かったことにする」ためのものではない。

### Issue スコープ外の扱い

`[ISSUE_SCOPE]` の「対象外」に該当する差分への指摘は、次のように扱う。

- `scope` フィールドに `"out-of-scope"` を入れる（それ以外は `"in-scope"`）
- **`severity` は本来の基準（上記「severity の判定基準」）どおりに付ける。スコープ外だからといって `Info` に落とさない**。規約の明文違反であれば `Warning` のまま返す
- PR 総合判定への影響は親スキルが `scope` で除外して制御する（Step 7）。**`severity` を判定除外の手段に使わない**。スコープ外の `Warning` を `Info` に丸めると「軽微だから直さなくてよい」と読み違えられ、指摘の重みが失われる
- 「対象外」が `（なし）`、または「対象: （判定不能。全差分をスコープ内として扱う）」の場合は、全 finding を `"in-scope"` として扱う。**推測でスコープ外を作らない**

スコープ外の finding は line comment ではなく body 地の文にまとめられ（Step 8-1）、バックログ Issue #599 に記録されて後日対応の対象になる（Step 9）。「今回の PR では対応しない」だけであり、「直さなくてよい」ではない。