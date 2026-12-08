# JRA 予想プロジェクト

JRA（中央競馬）の予想用資料の作成・レース予想・振り返りを行う作業フォルダ。
データは **JRA-VAN（JV-Link）→ EveryDB3 → Docker の MySQL** に取り込んで使う。
作業ルールは [CLAUDE.md](CLAUDE.md) を参照。

## ディレクトリ構造

```
JRA/
├── README.md                 # このファイル
├── CLAUDE.md                 # 作業ルール（資料作成・予想・振り返り）
├── .claude/                  # Claude Code 設定（skills / rules / hooks / settings.json）
├── .agents/
├── db/                       # JRA-VAN データ用 MySQL（Docker）
│   ├── docker-compose.yml    # MySQL 8.0 コンテナ定義
│   ├── .env                  # 接続情報・パスワード（共有しない）
│   └── backup/               # mysqldump の出力先（コンテナ内 /backup）
├── docs/
│   ├── adr/                  # 技術的な決定の記録（ADR。書式は 000-fmt.md）
│   └── plans/                # 作業計画メモ
└── {レース名}{開催年}/        # レースごとの資料・予想・結果検証
    └── 例: 阪神JF2026/阪神JF2026_馬体重一覧.xlsx
```

> **注意**: コンテナは WSL 上の Docker Engine で動かし、**起動・停止は WSL 側の `~/JRA/db` で行う**（Docker Desktop は使わない。ADR-003）。
> Windows 側の `F:\案件情報\JRA\db` にある compose 一式は旧い複製で、使わない。そこや PowerShell から `docker compose up` すると、Docker Desktop で別のコンテナが立ち上がるか、バックアップ用フォルダの参照先が変わってコンテナが作り直される。

## データベース

| 項目 | 値 |
|---|---|
| DBMS | MySQL 8.0（コンテナ名 `jravan-mysql`） |
| データベース | `jravan` |
| ユーザー | `everydb`（`jravan.*` の全権限） |
| パスワード | `db/.env` の `MYSQL_PASSWORD` |
| 文字コード / タイムゾーン | utf8mb4 / +09:00 |
| データ保存先 | Docker ボリューム `jravan-data` |

ポートは `127.0.0.1:3306` にだけ公開しているため、LAN 内の他の PC からは接続できない。

### Windows（ホスト OS）から接続

EveryDB3、Beekeeper Studio、A5:SQL Mk-2 などの GUI ツールはこちらを使う。

| 項目 | 値 |
|---|---|
| ホスト | `127.0.0.1`（または `localhost`） |
| ポート | `3306` |
| データベース | `jravan` |
| ユーザー | `everydb` |

疎通確認（PowerShell）:

```powershell
Test-NetConnection 127.0.0.1 -Port 3306
```

### WSL から接続

接続先は Windows と同じ **`127.0.0.1:3306`**。

```bash
# mysql クライアントを WSL に入れている場合
mysql -h 127.0.0.1 -P 3306 -u everydb -p jravan

# クライアントを入れていない場合はコンテナ内の mysql を使う
docker exec -it jravan-mysql mysql -u everydb -p jravan
```

Python などから接続する場合も、ホスト `127.0.0.1`・ポート `3306` を指定する。

### コンテナの操作（WSL のターミナルで実行）

```bash
cd ~/JRA/db
docker compose up -d             # 起動
docker compose down              # 停止（データはボリュームに残る）
docker compose ps                # 状態確認（healthy なら正常）
```

バックアップ（出力先は `db/backup/`）:

```bash
docker exec jravan-mysql sh -c 'mysqldump -uroot -p"$MYSQL_ROOT_PASSWORD" --single-transaction jravan > /backup/jravan_$(date +%Y%m%d).sql'
```
