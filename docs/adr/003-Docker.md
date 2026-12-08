| Status | 採用 |
|---|---|

# ADR-003: MySQL を WSL 上の Docker Engine で動かす（Docker Desktop は使わない）

## 1. コンテキストと課題

取り込み先の DB は MySQL 8.0 に決めた（ADR-002）。課題は MySQL を **どこで・どう動かすか** にあった。

2026-12-08 時点の状態は次のとおりで、どこから起動するかに決まりが無かった。

| 項目 | 状態 |
|---|---|
| compose 一式（`docker-compose.yml` / `.env`） | Windows 側 `F:\案件情報\JRA\db` と WSL 側 `~/JRA/db` の両方にあり、内容は同一 |
| Windows から起動した場合 | Docker Desktop のエンジンでコンテナが立ち上がった |
| 稼働中の `jravan-mysql` | WSL の Docker Engine（docker-ce 29.6.1、`unix:///var/run/docker.sock`）上で、 `/mnt/f/案件情報/JRA/db` を作業ディレクトリとして起動されていた |

起動元が 2 か所あると、片方から `docker compose up` したときに同名コンテナが別の定義で作り直される。

## 2. 決定要因（Decision Drivers）

- 設定ファイル（compose）1 つで作り直し・別 PC への移行ができること
- Docker Desktop を使わないこと（利用者の好みによる）
- 起動元を 1 か所に決め、同名コンテナが別の定義で作り直される事故を防ぐこと
- EveryDB3（Windows アプリ）から接続できること

## 3. 検討した選択肢

1. MySQL を Windows に直接インストールする
2. Docker Desktop でコンテナを動かす
3. WSL 上の Docker Engine でコンテナを動かし、compose 一式を WSL 側 `~/JRA/db` に置いてそこから起動する
4. WSL 上の Docker Engine でコンテナを動かし、compose 一式を Windows 側 `F:\案件情報\JRA\db` に置いて `/mnt/f` 経由で起動する

## 4. 却下した選択肢と理由

### 1. Windows への直接インストール

作り直しや別 PC への移行のたびにインストール・設定をやり直すことになり、設定内容もファイルとして残らない。

### 2. Docker Desktop

利用者が Docker Desktop を使いたくないため採らない。

### 4. compose 一式を Windows 側に置く

F: 側に置く理由は特に無かった。WSL からは `/mnt/f` 経由のアクセスになり遅く、 WSL の Docker Engine と組み合わせるなら WSL のファイルシステムに置く方が自然である。

## 5. 決定

**WSL 上の Docker Engine でコンテナとして動かし、compose 一式は WSL 側 `~/JRA/db` を正本としてそこから起動する**（選択肢 3）を採用する。 Docker Desktop は使わない。

### 5-1. 起動・停止は WSL のターミナルから行う

Windows 側から `docker compose` を実行すると Docker Desktop のエンジンでコンテナが立ち上がるため、 起動・停止は必ず WSL のターミナルから行う。

2026-12-08 時点で、WSL の `docker compose` は Docker Desktop 由来のプラグイン （`/usr/local/lib/docker/cli-plugins/docker-compose`、v2.39.2-desktop.1）が優先して使われている。 apt で導入済みの `docker-compose-plugin`（5.3.0）に揃えるかは未決。

### 5-2. 起動元を WSL 側 `~/JRA/db` に移す（2026-12-08 実施済み）

それまで `/mnt/f/案件情報/JRA/db` から起動されていたコンテナを、`~/JRA/db` から起動し直した。 バックアップ用バインドマウント（`./backup`）の参照先が変わるためコンテナは作り直しになったが、 移行時点で `jravan` にテーブルは無く、失われたデータは無い（データは §5-3 のボリュームに残る）。

移行後に次を確認した。

- コンテナの作業ディレクトリが `/home/sugiharayutaka/JRA/db`、バックアップ先が `~/JRA/db/backup` になっている
- `everydb` で `jravan` に接続し、書き込み（作成→登録→読み出し→削除）ができる
- WSL・Windows の両方から `127.0.0.1:3306` に接続できる

Windows 側 `F:\案件情報\JRA\db` の compose 一式は旧い複製であり、使わない。

### 5-3. データは名前付きボリューム `jravan-data` に置く

Windows のフォルダを直接マウントすると遅いため、データディレクトリ（`/var/lib/mysql`）は Docker の名前付きボリュームに置く。 コンテナを作り直してもデータは残る。消すときは `docker compose down -v` を明示的に実行する。

バックアップ（mysqldump）の出力先だけは `./backup` をバインドマウントし、ホスト側から取り出せるようにする。

### 5-4. ポートは 127.0.0.1 にだけ公開する

`127.0.0.1:3306` にだけ公開し、LAN 内の他の PC からは接続できないようにする。 WSL・Windows（EveryDB3・GUI クライアント）のどちらからも `127.0.0.1:3306` で接続できることを確認済み（2026-12-08）。

### 5-5. 受け入れたトレードオフ

- **WSL が起動している間しか DB を使えない**。WSL が止まっていると DB も止まり、EveryDB3 や GUI クライアントから接続できない
- **Windows から WSL への localhost 転送に依存する**。EveryDB3（Windows）が `127.0.0.1:3306` で接続できるのは、 WSL が localhost の通信を Windows から転送しているためである。WSL のネットワーク設定を変えると接続できなくなる可能性がある

それでも採用する理由: Docker Desktop を使わずに、compose 1 つで作り直し・移行ができる。 WSL の起動状態に依存する点は、DB を使うのが手元の PC で作業している間だけであるため問題にならない （どこからでも使えるようにする話は ADR-004 で扱う）。

## 6. 関連情報

- 定義の正典: `db/docker-compose.yml`、接続先・操作手順: `README.md`
- ADR-002: JV-Link のデータを EveryDB3 で MySQL 8.0 に取り込む — MySQL のバージョン・認証方式・一括投入向け設定
- ADR-004: 将来、MySQL を AWS EC2 に移す — §5-4 の 127.0.0.1 限定公開と §5-5 のトレードオフを移行時に見直す
