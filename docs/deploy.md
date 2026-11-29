# Cloud Run デプロイ手順

Google Cloud を初めて使う人向けに、Cloud Run へデプロイして公開するまでの手順と、各手順の意味を説明します。アプリの構成と設定値の理由は `architecture.md` の「インフラとデプロイ」「デプロイの確認と戻し方」「利用制限」「コールドスタート対策」を参照してください。

コマンドはすべて Dev Container のターミナルで、リポジトリのルート(`/workspaces/oulipo-s-7`)で実行する前提です。Dev Container には Docker が無いため、イメージは Google Cloud 側(Cloud Build)で作ります。

## 全体の流れ

```text
準備                    Google Cloud の設定                    公開と確認
① gcloud を入れる  ─▶  ③ プロジェクト作成     ─▶  ⑥ 予算のアラート  ─▶  ⑦ イメージのビルド
② ログイン              ④ API を有効にする                              ⑧ デプロイ
                        ⑤ サービスアカウントと                          ⑨ 動作の確認
                          イメージの置き場所                            ⑩ 切り替えと戻し方
```

①〜⑥は最初の1回だけ行います。コードを更新したときは⑦〜⑩を繰り返します。

### 最初に決めておくこと

| 項目 | 値 | 理由 |
| --- | --- | --- |
| プロジェクト | **組織の中に、このアプリ用に新しく作る** | 他のアプリと請求・権限を混ぜない。組織の権限とセキュリティのルールがまとめて効く |
| リージョン(サーバーを置く場所) | `asia-northeast1`(東京) | 主な利用者が日本(`architecture.md`「Cloud Runの設定」) |
| サービス名 | `s7-maker` | Dockerのイメージ名(`README.md`)と揃える |
| 月額費用の上限 | ¥500 | `product-requirements.md`「運用」。⑥の予算のアラートに使う |

### 事前に必要なもの

* 組織(Google Workspace または Cloud Identity)の Google アカウントで、組織の中にプロジェクトを作れる権限(プロジェクト作成者)があること
* **請求先アカウント**: Cloud Run を使うには、クレジットカードを登録した請求先アカウントが必要です。Cloud Run には毎月の無料枠があり、少ないアクセスなら費用はほとんどかかりませんが、登録自体は必須です。予算を円で設定するため、請求先アカウントの通貨は日本円にします

本アプリは秘密情報(APIキーなど)を持たず、実行時に Google Cloud の API を呼びません(`architecture.md`「セキュリティアーキテクチャ」)。そのため Secret Manager は使わず、実行用のサービスアカウントにも権限を付けません。

## ① gcloud(Google Cloud のコマンドツール)を入れる

**意味**: Google Cloud をターミナルから操作するための公式ツールです。ブラウザの管理画面(コンソール)でできることを、コマンドで行えます。

Dev Container(Debian 12)では、公式の apt リポジトリから入れます。

```bash
sudo apt-get update
sudo apt-get install -y apt-transport-https ca-certificates gnupg curl
curl -fsSL https://packages.cloud.google.com/apt/doc/apt-key.gpg | sudo gpg --batch --yes --dearmor -o /usr/share/keyrings/cloud.google.gpg
echo "deb [signed-by=/usr/share/keyrings/cloud.google.gpg] https://packages.cloud.google.com/apt cloud-sdk main" | sudo tee /etc/apt/sources.list.d/google-cloud-sdk.list
sudo apt-get update
sudo apt-get install -y google-cloud-cli
gcloud --version
```

> Dev Container を作り直すと gcloud は消えます(`.devcontainer/` には入れていません)。そのときはこの手順をもう一度実行してください。ログインの情報も消えるため、②も必要です。

## ② ログインする

**意味**: gcloud に、あなたの Google アカウントで操作する権限を与えます。

```bash
gcloud auth login --no-launch-browser
```

Dev Container の中ではブラウザが開かないため、`--no-launch-browser` を付けます。表示された URL を手元のブラウザで開き、組織の Google アカウントでログインして許可し、表示されたコードをターミナルに貼り付けます。

> コードを入力するため、**VS Code のターミナル**(Dev Container の中)で実行してください。Claude Code のプロンプトの `!` で実行すると、入力ができずに `EOFError` で終わります。

## ③ プロジェクトを作り、請求先アカウントをつなぐ

**意味**: プロジェクトは、Google Cloud で使うものをまとめる「箱」です。費用も権限もプロジェクト単位で管理されます。組織の中に作ると、組織の権限とセキュリティのルール(組織のポリシー)がプロジェクトにも適用されます。

### 3-1. 請求先アカウントを用意する

まだ持っていない場合は、ブラウザで Google Cloud コンソールの「お支払い」を開き、クレジットカードを登録して作成します。

### 3-2. 組織の中にプロジェクトを作る

プロジェクト ID は世界中で重複しない名前にする必要があります(例: `s7-maker-` の後に好きな英数字)。以降のコマンドで使うため、最初に変数に入れておきます。

```bash
# 組織の ID(数字)を調べる
gcloud organizations list

# 自分で決めたプロジェクト ID と、調べた組織の ID に置き換える
PROJECT_ID=s7-maker-xxxx
ORGANIZATION_ID=123456789012

gcloud projects create "$PROJECT_ID" --name="S7 Maker" --organization="$ORGANIZATION_ID"

# 以降のコマンドの既定のプロジェクトとリージョンを設定する
gcloud config set project "$PROJECT_ID"
gcloud config set run/region asia-northeast1
```

「既に使われている」というエラーが出たら、別の ID にしてください。失敗しても何も作られません。表示名(`--name`)に使えるのは英数字・空白・ハイフン・引用符・感嘆符だけで、`+` は使えません(そのため「S7 Maker」にしています)。

### 3-3. 請求先アカウントをつなぐ

```bash
# 請求先アカウントの ID(XXXXXX-XXXXXX-XXXXXX の形)を調べる
gcloud billing accounts list

# 調べた ID に置き換える(⑥でも使う)
BILLING_ACCOUNT=XXXXXX-XXXXXX-XXXXXX

gcloud billing projects link "$PROJECT_ID" --billing-account="$BILLING_ACCOUNT"
```

### 途中で再開するとき

ターミナルを閉じると変数は消えます。再開するときは、次をまとめて実行してから続きの手順に進んでください(値は自分のものに置き換える)。

```bash
PROJECT_ID=s7-maker-xxxx
BILLING_ACCOUNT=XXXXXX-XXXXXX-XXXXXX
REGION=asia-northeast1
SERVICE=s7-maker
IMAGE="$REGION-docker.pkg.dev/$PROJECT_ID/s7-maker/s7-maker"
BUILD_SA="s7-build@$PROJECT_ID.iam.gserviceaccount.com"
RUNTIME_SA="s7-runtime@$PROJECT_ID.iam.gserviceaccount.com"
gcloud config set project "$PROJECT_ID"
```

## ④ 使うサービス(API)を有効にする

**意味**: Google Cloud のサービスは、プロジェクトごとに「使う」と宣言してから使います。

```bash
gcloud services enable \
  run.googleapis.com \
  cloudbuild.googleapis.com \
  artifactregistry.googleapis.com \
  billingbudgets.googleapis.com
```

| サービス | 役割 |
| --- | --- |
| Cloud Run | アプリを動かし、公開 URL を発行する |
| Cloud Build | ソースコードから Docker イメージを作る(`Dockerfile` のマルチステージビルド) |
| Artifact Registry | 作った Docker イメージを保管する |
| Cloud Billing Budget | ⑥の予算のアラートを設定する |

1〜2分かかることがあります。

## ⑤ サービスアカウントとイメージの置き場所を作る

**意味**: サービスアカウントは、人ではなくプログラムが Google Cloud を操作するときに使うアカウントです。用途ごとに分け、必要な権限だけを与えます。

| サービスアカウント | 使う場面 | 権限 |
| --- | --- | --- |
| `s7-build` | ⑦で Cloud Build がイメージを作るとき | ソースの読み取り、ビルドのログの書き込み、イメージの置き場所への書き込み |
| `s7-runtime` | Cloud Run でアプリが動くとき | **なし**(アプリは Google Cloud の API を呼ばない) |

Google が自動で作る既定のサービスアカウント(Compute Engine の既定のサービスアカウント)は使いません。組織の外のプロジェクトでは、これにプロジェクトのほぼすべてを変更できる「編集者」の権限が付くことがあり、組織の中のプロジェクトでは逆に何の権限も付きません(組織のポリシー `iam.automaticIamGrantsForDefaultServiceAccounts`)。どちらにしても、専用のものを作るほうが権限が分かりやすくなります。

### 5-1. サービスアカウントを作る

```bash
REGION=asia-northeast1
BUILD_SA="s7-build@$PROJECT_ID.iam.gserviceaccount.com"
RUNTIME_SA="s7-runtime@$PROJECT_ID.iam.gserviceaccount.com"

gcloud iam service-accounts create s7-build --display-name="S7 Maker のビルド"
gcloud iam service-accounts create s7-runtime --display-name="S7 Maker の実行"
```

### 5-2. イメージの置き場所(Artifact Registry のリポジトリ)を作る

**意味**: ⑦で作るイメージを保管する場所です。古いイメージは、クリーンアップポリシーで自動で消します。前の版へ戻せるよう、直近の3つは残します(`architecture.md`「デプロイの確認と戻し方」)。

```bash
IMAGE="$REGION-docker.pkg.dev/$PROJECT_ID/s7-maker/s7-maker"

gcloud artifacts repositories create s7-maker \
  --repository-format=docker \
  --location="$REGION" \
  --description="S7 Maker のイメージ"

gcloud artifacts repositories set-cleanup-policies s7-maker \
  --location="$REGION" \
  --policy=deploy/cloudrun/cleanup-policy.json
```

`deploy/cloudrun/cleanup-policy.json` は「直近3つを残し、それより古いものを消す」設定です。`--dry-run` を付けなければ、実際に消す動作になります(`gcloud artifacts repositories describe s7-maker --location="$REGION"` の `cleanupPolicyDryRun` が空なら、消す動作です)。

### 5-3. ビルド用のサービスアカウントに権限を付ける

```bash
# イメージの置き場所への書き込み(このリポジトリだけ)
gcloud artifacts repositories add-iam-policy-binding s7-maker \
  --location="$REGION" \
  --member="serviceAccount:$BUILD_SA" \
  --role="roles/artifactregistry.writer"

# ビルドのログの書き込み
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:$BUILD_SA" \
  --role="roles/logging.logWriter" --condition=None

# アップロードしたソースの読み取り(gcloud が Cloud Storage に置く)
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:$BUILD_SA" \
  --role="roles/storage.objectViewer" --condition=None
```

実行用の `s7-runtime` には何も付けません。Cloud Run がイメージを取得する権限は、Cloud Run 自身(サービスエージェント)が持っています。

## ⑥ 予算のアラートを設定する

**意味**: 費用が上限(月¥500)に近づいたら、メールで知らせます。**公開する前に**設定します。

```bash
gcloud billing budgets create \
  --billing-account="$BILLING_ACCOUNT" \
  --display-name="S7 Maker 月額" \
  --budget-amount=500JPY \
  --filter-projects="projects/$PROJECT_ID" \
  --threshold-rule=percent=0.5 \
  --threshold-rule=percent=0.9 \
  --threshold-rule=percent=1.0
```

通知は、請求先アカウントの管理者にメールで届きます。

> ⚠️ 予算のアラートは**知らせるだけで、費用を止めません**。費用の伸びは、最大3台の制限(⑧)と利用制限(`architecture.md`「利用制限」)で抑えます。上限を超えそうなときの対応は「デプロイ後の運用」を参照してください。

## ⑦ イメージをビルドする

**意味**: 手元のソースコードを Google Cloud に送り、Cloud Build が `Dockerfile` からイメージを作って⑤の置き場所に保管します。ビルドの中で日本語WordNetを取得し、変換用辞書を作ります(`architecture.md`「コンテナのビルド」)。

```bash
SERVICE=s7-maker
TAG=$(git rev-parse --short HEAD)

gcloud builds submit \
  --config=deploy/cloudrun/cloudbuild.yaml \
  --region="$REGION" \
  --service-account="projects/$PROJECT_ID/serviceAccounts/$BUILD_SA" \
  --substitutions="_IMAGE=$IMAGE,_TAG=$TAG" \
  .
```

| 項目 | 意味 |
| --- | --- |
| `--config` | ビルドの手順。`Dockerfile` が BuildKit の機能(`RUN --mount`)を使うため、BuildKit を有効にして `docker build` する |
| `--service-account` | ⑤の `s7-build` でビルドする |
| `_TAG` | イメージのタグをコミットのハッシュにする。どのコードから作ったイメージかが分かる |
| `.` | リポジトリのルートを送る。`.gitignore` で除外したもの(`node_modules`、`data/source` など)は送られない |

**main の、コミット済みの状態でビルドしてください**(未コミットの変更もそのまま送られ、タグのハッシュと中身がずれるため)。ビルドには3〜5分かかります(2026-11-29の初回は3分22秒)。最後に `SUCCESS` と表示されれば完了です。

## ⑧ デプロイする

**意味**: ⑦のイメージで Cloud Run のサービスを作り(2回目からは新しい版=リビジョンを足し)、公開 URL を発行します。

```bash
gcloud run deploy "$SERVICE" \
  --image="$IMAGE:$TAG" \
  --region="$REGION" \
  --service-account="$RUNTIME_SA" \
  --memory=1Gi \
  --cpu=1 \
  --concurrency=20 \
  --timeout=30 \
  --min-instances=0 \
  --max-instances=3 \
  --cpu-boost \
  --startup-probe=httpGet.path=/readyz,periodSeconds=1,failureThreshold=30,timeoutSeconds=1 \
  --set-env-vars=S7_TRUSTED_PROXY_HOPS=1 \
  --no-invoker-iam-check \
  --no-traffic \
  --tag=candidate
```

| オプション | 意味 |
| --- | --- |
| `--memory` / `--cpu` / `--concurrency` / `--timeout` | `architecture.md`「Cloud Runの設定」の値(1GiB、1 vCPU、同時20リクエスト、30秒) |
| `--min-instances=0` | アクセスが無いときはサーバーを0台にして、費用をかけない |
| `--max-instances=3` | 3台までに抑える。利用制限は台数ごとに数えるため、実際の上限が3倍を超えないようにする |
| `--cpu-boost` | 起動の間だけ CPU を増やし、コールドスタートを短くする |
| `--startup-probe` | `/readyz` が200を返したら(変換用辞書の読み込みが終わったら)起動したとみなす。1秒ごとに、30秒まで確かめる。Cloud Run は起動確認が通るまでの間だけ CPU を十分に割り当てるため、辞書の読み込みをその間に済ませる(`architecture.md`「コールドスタート対策」) |
| `S7_TRUSTED_PROXY_HOPS=1` | Cloud Run は `X-Forwarded-For` の末尾に実際の接続元を足して渡す。末尾から1番目を接続元として使う |
| `--no-invoker-iam-check` | ログインなしで誰でも使えるようにする(一般公開)。下の補足を参照 |
| `--no-traffic` / `--tag=candidate` | 新しい版に利用者のリクエストを流さず、確認用の URL だけを発行する(⑨で確かめてから⑩で切り替える) |

**初めてのデプロイのとき**は、まだ前の版が無いため `--no-traffic` と `--tag` は付けられません。この2つを外して実行します(新しい版がすぐに公開されます)。その場合も、⑨の確認は公開 URL に対して行います。

> **一般公開の方法について**: 一般公開には、`--allow-unauthenticated`(誰でも呼べるという権限 `allUsers` をサービスに付ける)を使う方法もあります。組織の中のプロジェクトでは、組織のポリシー(ドメインで制限した共有 `iam.allowedPolicyMemberDomains`)により `allUsers` を付けられないことが多いため、呼び出し元の権限の確認そのものを外す `--no-invoker-iam-check` を使います。組織のポリシーを緩める必要はありません。

## ⑨ 動作を確かめる

**意味**: 利用者に見せる前に、新しい版が正しく動くことを確かめます(`architecture.md`「デプロイの確認と戻し方」)。

```bash
# 確認用の URL(初回は公開 URL)
CANDIDATE_URL=$(gcloud run services describe "$SERVICE" --region="$REGION" \
  --format='value(status.traffic[].url)' | tr ';' '\n' | grep '^https://candidate---')
echo "$CANDIDATE_URL"

scripts/check-deployment.sh "$CANDIDATE_URL"
```

初回は `CANDIDATE_URL` の代わりに公開 URL を使います。

```bash
URL=$(gcloud run services describe "$SERVICE" --region="$REGION" --format='value(status.url)')
scripts/check-deployment.sh "$URL"
```

`scripts/check-deployment.sh` が確かめること:

| 確認 | 内容 |
| --- | --- |
| 起動 | `/api/v1/meta` が200になるまで待ち、かかった秒数を表示する(台数0からならコールドスタートの目安) |
| 変換 | 標準の文章(`wagahai`)を五十音順で変換し、スナップショット(`server/tests/snapshot/expected/wagahai.gojuon.json`)と一致する |
| 画面 | `/` が HTML で、`Content-Security-Policy` が付いている |
| 接続元の取り方 | `X-Forwarded-For` の先頭を毎回変えて送っても、同じ接続元として数えられ、上限で429になる(`S7_TRUSTED_PROXY_HOPS` が正しい) |

`/healthz`・`/readyz` は確かめません。どちらも起動確認の専用です。`/healthz` は、Cloud Run では Google の前段の予約のパスになっていて、外からは404(Google のエラーページ)になります(`/readyz` は外からも届きます)。⑧の `--startup-probe` はコンテナに直接届くので、デプロイが成功したことで、辞書の読み込みまで終わっていることが分かります。

> 最後の確認で、`/api/v1/meta` の利用制限(1分間に120回)を使い切ります。実行してから1分間は、同じ回線からのアクセスの一部が429になります。

### ブラウザでの確認

URL をブラウザで開き、文章を入力して変換できること、「このアプリについて」が表示されることを確かめます。

### ログの確認

うまく動かないときは、サーバーのログを確認します。

```bash
gcloud run services logs read "$SERVICE" --region="$REGION" --limit=50
```

## ⑩ 切り替える・戻す

**意味**: ⑨で確かめた新しい版に、利用者のリクエストを流します。問題が見つかったら前の版へ戻します。

```bash
# 版の一覧(新しい順)。左の名前がリビジョン名
gcloud run revisions list --service="$SERVICE" --region="$REGION"

# いま利用者のリクエストを受けている版を控えておく(戻すときに使う)
PREVIOUS_REVISION=$(gcloud run services describe "$SERVICE" --region="$REGION" \
  --format='value(status.traffic[0].revisionName)')
NEW_REVISION=$(gcloud run services describe "$SERVICE" --region="$REGION" \
  --format='value(status.latestCreatedRevisionName)')

# 新しい版に切り替える
gcloud run services update-traffic "$SERVICE" --region="$REGION" \
  --to-revisions="$NEW_REVISION=100"
```

前の版へ戻すとき:

```bash
gcloud run services update-traffic "$SERVICE" --region="$REGION" \
  --to-revisions="$PREVIOUS_REVISION=100"
```

⑨の確認で失敗したら、切り替えずにそのままにします(利用者には前の版が見え続けます)。原因を直してから⑦からやり直します。

## デプロイ後の運用

| やりたいこと | 方法 |
| --- | --- |
| コードを更新した | main にマージしてから、⑦〜⑩を実行する |
| 前の版に戻したい | ⑩の「前の版へ戻すとき」 |
| 費用が上限を超えそう | まず請求の内訳(コンソールの「お支払い」→「レポート」)で原因を見る。乱用なら最大台数を下げる(`gcloud run services update "$SERVICE" --region="$REGION" --max-instances=1`)。それでも足りなければ一時的に止める |
| 一時的に止めたい | `gcloud run services update "$SERVICE" --region="$REGION" --invoker-iam-check`(一般公開をやめる。`--no-invoker-iam-check` で再開) |
| すべて消したい | `gcloud projects delete "$PROJECT_ID"`(30日以内なら復元できる) |

費用の目安: 台数0のときは Cloud Run の費用はかかりません。主にかかるのは、リクエストを処理している時間の CPU・メモリ(無料枠あり)、イメージの保存(Artifact Registry。0.5GB を超えた分)、ビルドの時間(Cloud Build。無料枠あり)です。

## つまずきやすい点

| 症状 | 対処 |
| --- | --- |
| ③で「権限がない」と出る | 組織の中にプロジェクトを作るには、組織の管理者からプロジェクト作成者(`roles/resourcemanager.projectCreator`)の権限をもらう必要がある |
| ⑥で「通貨が違う」と出る | 請求先アカウントの通貨が円でない。その通貨の額で `--budget-amount` を指定する |
| ⑦でビルドの権限エラーが出る | ⑤-3の権限を確認する。エラーに表示されたサービスアカウントとロールが `s7-build` 以外なら、`--service-account` を付け忘れている |
| ⑦で `the --mount option requires BuildKit` と出る | `--config=deploy/cloudrun/cloudbuild.yaml` を付けずに実行している(BuildKit が有効にならない) |
| ⑧で組織のポリシーのエラーが出る(`run.managed.requireInvokerIam`) | 組織のポリシーで、呼び出し元の確認を外すことが禁止されている。組織の管理者に、このプロジェクトだけ例外にしてもらう |
| `/healthz` を開くと404(Google のエラーページ)になる | 正常。Cloud Run の予約のパスで、外からは届かない(⑨の補足)。起動確認には `/readyz` を使っている |
| ⑧で起動確認が失敗する(`STARTUP HTTP probe failed`) | 30秒以内に辞書の読み込みが終わっていない。ログで、辞書の読み込みのエラー(`ERROR`)が出ていないか、`--cpu-boost` と `--memory=1Gi` が付いているかを確かめる |
| ③で「display name contains invalid characters」と出る | 表示名に `+` などの使えない文字がある。英数字・空白・ハイフンだけにする |
| ⑨の接続元の確認が失敗する | `S7_TRUSTED_PROXY_HOPS` が1になっているか確認する(`gcloud run services describe "$SERVICE" --region="$REGION"`)。それでも失敗するなら、アプリの `WARNING`(接続元を取れなかった)がログに出ていないか見る |
| ⑨の起動待ちで時間切れになる | ログで辞書の読み込みのエラーを探す(読み込みに失敗するとプロセスが終了し、Cloud Run が再起動を繰り返す)。`--memory` が1Gi未満になっていないか確認する |
| 変数が空でコマンドが失敗する | ターミナルを開き直した。③の「途中で再開するとき」を実行する |

## 関連ドキュメント

- `architecture.md` - 「インフラとデプロイ」「デプロイの確認と戻し方」「利用制限」「コールドスタート対策」「費用の見込み」
- `development-guidelines.md` - 「よく使うコマンド」(コンテナを手元でビルドして確かめる方法)
- `deploy/cloudrun/` - Cloud Build の設定とクリーンアップポリシー
- `scripts/check-deployment.sh` - デプロイした版の確認
- `.github/workflows/docker.yml` - Dockerイメージのビルドと起動の確認を行うCI
