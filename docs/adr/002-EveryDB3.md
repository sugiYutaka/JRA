| Status | 採用 |
|---|---|

# ADR-002: JV-Link のデータを EveryDB3 で MySQL 8.0 に取り込む

## 1. コンテキストと課題

過去データは JRA-VAN（JV-Link）から初月に一括取得する（ADR-001）。JV-Link が返すのは固定長のレコードであり、 そのままでは SQL で集計・分析できない。

課題は、JV-Link のデータを **どうやって RDB に入れるか** と、取り込み先の **DB 製品に何を使うか** にあった。 取り込みは初月の過去データの全件取り込みが中心であり、大量の一括 INSERT に耐えられる必要がある。

## 2. 決定要因（Decision Drivers）

- JV-Link のデータを、取り込み処理を自作せずに RDB へ入れられること
- 取り込み先 DB は、自分が使い慣れていて、EveryDB3 での利用実績があり、無料で軽く動かせること
- EveryDB3（Windows アプリ）の DB ドライバから問題なく接続できること
- 初回の全件取り込み（大量の一括 INSERT）に耐えられること
- テーブル設計の自由度は評価軸に入れない（EveryDB3 が作るテーブル構造をそのまま使う）

## 3. 検討した選択肢

1. EveryDB3 で MySQL に取り込む
2. EveryDB3 で SQL Server に取り込む
3. EveryDB3 で PostgreSQL に取り込む
4. EveryDB3 で SQLite / Access に取り込む
5. JV-Link を呼び出して DB に書き込む処理を自作する

## 4. 却下した選択肢と理由

### 5. 取り込み処理の自作

JV-Link のレコード仕様は種類が多く、パース・テーブル設計・取り込み処理をすべて作る必要がある。 取り込みは初月の一括取得が中心であり（ADR-001）、そのために処理を自作する価値は無い。EveryDB3 で自動化できるため採らない。

### 2. SQL Server

有償版の機能は不要で、MySQL に比べて動作が重い。

### 3. PostgreSQL

MySQL の方が使い慣れており、EveryDB3 での利用例も多い。

### 4. SQLite / Access

ファイル型 DB は手軽だが、大量データの扱いや、外部ツール（GUI クライアント・Python）からの同時接続に向かない。

## 5. 決定

JV-Link のデータを **EveryDB3 で MySQL に取り込む**（選択肢 1）を採用する。

- EveryDB3 が JV-Link のデータを RDB に自動で取り込むため、取り込み処理を自作しなくて済む
- MySQL は使い慣れていて、EveryDB3 での利用実績があり、無料で軽い

DB 名は `jravan`、EveryDB3 が使うユーザーは `everydb`（`jravan.*` の全権限）とする。

### 5-1. MySQL は 8.0 系に固定し、既定の認証方式を mysql_native_password にする

EveryDB3 側の MySQL ドライバとの認証互換性を優先する。8.0 の既定の `caching_sha2_password` は古いドライバで接続できないことがあるため、 `--default-authentication-plugin=mysql_native_password` を指定する。

- `mysql_native_password` は 8.0 で非推奨（起動ログに警告が出る）であり、8.4 以降では既定で無効になる。 **8.0 系から上げるときは、EveryDB3 のドライバが `caching_sha2_password` に対応しているかを先に確認する**
- 文字コードは `utf8mb4`（照合順序 `utf8mb4_0900_ai_ci`）、タイムゾーンは `+09:00` とする

### 5-2. 一括投入向けの設定にする

初月の全件取り込みでは大量の一括 INSERT が走るため、次を設定する。

| 設定 | 値 | 目的 |
|---|---|---|
| `max_allowed_packet` | 256M | 大きな一括 INSERT 文を受け付ける |
| `innodb_buffer_pool_size` | 2G | 取り込み・集計時のキャッシュを増やす |
| `innodb_redo_log_capacity` | 1G | 大量書き込み時のチェックポイント頻度を下げる |

`innodb_buffer_pool_size` は WSL に割り当てたメモリに収まる範囲で決めている。メモリ割り当てを変えたときは見直す。

### 5-3. 受け入れたトレードオフ

- **テーブル設計は EveryDB3 に任せる**。テーブル名・列名・型は EveryDB3 が決めたものを使い、自分では設計しない。 契約終了後に週次バッチ（ADR-005）で新しいデータを足すときも、このテーブル構造に合わせて書き込む
- **EveryDB3 に依存する**。EveryDB3 の開発が止まった場合、JV-Link からの取り込みができなくなる。 ただし EveryDB3 を使うのは初月の全件取り込みだけであり（ADR-001）、取り込み後の DB は EveryDB3 が無くても使える

それでも採用する理由: 取り込み処理とテーブル設計を自作する手間が無くなり、初月のうちに過去データを確実に DB 化できる。 依存のリスクは、EveryDB3 を使う期間が初月に限られるため小さい。

## 6. 関連情報

- 設定の正典: `db/docker-compose.yml`、接続情報: `db/.env`
- ADR-001: 過去データは JRA-VAN から初月に一括取得し、契約は継続しない — 取り込む対象と期間
- ADR-003: MySQL を WSL 上の Docker Engine で動かす — 取り込み先 DB の実行環境
- ADR-005: 新しいデータは AWS Lambda のバッチで JRA 公式サイトから 1 分間隔で取得する — §5-3 のテーブル構造に合わせて書き込む（提案）
