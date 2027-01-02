# TopOntoLogy

🌐 [GitHub Pages](https://myon-bioinformatics.github.io/TopOntoLogy/) · 🏠 [Portfolio](https://myon-bioinformatics.github.io/)

<img src="https://myon-bioinformatics.github.io/TopOntoLogy/icon.png" alt="TopOntoLogy アイコン" width="160" height="160">

**TopOntoLogy** は、Topology（トポロジー）と Ontology（オントロジー）を組み合わせた造語。

トポロジーが扱う「構造とつながり」と、オントロジーが扱う「意味と概念の体系」。
その対応関係を探るためのプロジェクトです。

<img src="https://myon-bioinformatics.github.io/TopOntoLogy/favicon.png" alt="" width="32" height="32"> [ファビコン（32 × 32 px）](https://myon-bioinformatics.github.io/TopOntoLogy/favicon.png)

## 関係の意味ごとに構造を調べる

![TaxOntOy の関係分類表と OnTautoLogy のグラフを組み合わせ、分類ごとに閉路・連結成分・到達可能性などを調べ、JSON・テキスト・Mermaid 図に出力する流れ](docs/assets/repository-concept.jpg)

グラフとプロファイルを引数で渡します。分類表を省くと TaxOntOy の `otl-relations.toon`（TOON） を使います。ONTO・OnTautoLogy・分類表は `vendor/` に置いた固定の写し（`vendor.lock.json`）を使うので、隣の checkout も `PYTHONPATH` も環境変数も要りません。Python 3.12 以降の標準ライブラリだけを使います。📜 分類表は TOON でも JSON でもよく、Ironmate の `parse_json_or_toon`（`vendor/json_structure.py`、TOON コーデックは `vendor/toon_format/`、どちらも `vendor.lock.json` で固定）で読みます。

ONTO の提供機能は `onto.py` の CLI と `ontolib/` の Python API です。TopOntoLogy は `onto.Graph` と `ontolib.graph_algorithms` の次数・弱連結成分・DAG最長経路・循環証跡・トポロジカル順序を利用します。元の辺行の重複と数値・文字列のIDを保つ射影だけを担当し、独自の次数・成分探索・深度計算は持ちません。

📦 提供元はすべて固定の写しです。`vendor/onto.py` と `vendor/ontolib/graph_algorithms.py`（ONTO）、`vendor/tautolib/ontautology_graphs.py`（OnTautoLogy）、それが使う `vendor/pythlib/conditions.py`（PythDRagoras）・`vendor/gh_identity.py`・`vendor/xprobe.py`、既定の分類表 `vendor/otl-relations.toon`（TaxOntOy）。出典のコミットと同一性は `vendor.lock.json` に記録し、follow-main で各 main に追従します。

起動時に `vendor/` を `sys.path` の先頭へ足し、読み込んだモジュールの出どころが `vendor/` でなければ使いません（`topolib.pinned`）。隣の checkout を探す仕組み（`--onto-root` / `--taxontoy-root` / `--otl-root`、`ONTO_ROOT` / `TAXONTOY_ROOT` / `OTL_ROOT`、`topolib/onto_path.py`）は廃止しました。固定 SHA でインストールした `topontology` は、写しと分類表を `share/topontology/` から読み、単体で動きます（`topolib.shipped`）。

```sh
python -S topontology.py audit.json audit
python -S topontology.py audit.json audit --format text
python -S topontology.py before.json concepts --compare after.json
python -S topontology.py audit.json concepts --format mermaid --class hierarchy
python -S topontology.py audit.json audit --classification my-relations.toon
```

位置引数は `グラフ プロファイル` です。分類表は既定の表を使い、別の表は `--classification` で明示します。

導入した環境ではコマンド名は `topontology` です。読み取り専用で、ネットワークへは出ません。書き出すのは標準出力か、`-o` で指定したファイルだけです。

分類ごとに次を返します。

- 辺数、端点に現れるノード数、異なる複数の直接の始点から辺を受ける終点 ID (`multiple_sources`)
- 代表的な閉路（既定は最大 5 件、`--cycle-limit` で変更）。検出は ONTO の `relation_cycles`
- 次数の要約（入・出・合計の最大と、始点・終点の数）
- 弱連結成分の個数と大きさ
- 最長の有向路の長さ（辺の数）。ONTO の `topological_order`（`graphlib.TopologicalSorter`）が閉路を見つけた分類では `depth` は null で、`order_cycle` にその閉路を残します
- 独立閉路 `independent_cycles`。辺数を E、端点の数を V、弱連結成分の数を C として E − V + C。有向閉路がなくても、無向にしたときに近道があると 1 以上になります。同梱の hierarchy は A→B、B→C、A→C で、有向閉路はなく深さは 2、独立閉路は 1 です

分類表にない辺の数も返します。`schema` の無い表では、類似関係の往復も閉路として数えます。`/1`、`/2`、`/3` で `direction` が `mutual` または `undirected` の往復は、数える前に畳みます。階層の循環を調べるときは hierarchy 欄を使います。

分類表の `schema` が `taxontoy-relations/1`、`taxontoy-relations/2`、または `taxontoy-relations/3` のとき、プロファイルは `audit`、`concepts`、`cases` です。`/3` は任意の `repos` も読めます。`schema`、`direction`、`excluded` はいずれの版でもプロファイルではありません。`properties` は、値がすべて文字列の関係名からクラス名への対応なら、利用者のプロファイルとして読みます。予約された宣言（`classes` と `relations` だけを持ち、それぞれの値がオブジェクト）はプロファイルではありません。`properties.classes.<分類>.acyclic` がオブジェクトのときだけ、その分類は非循環を宣言します。文字列などオブジェクト以外は利用者のデータで、宣言には数えません。宣言と利用者の対応が同じオブジェクトに混ざっているときは、終了コード 1 でその旨を知らせます。`taxontoy-relations/` の知らない版（`/9` など）は、終了コード 1 で版が未知だと知らせます。`schema` の無い表は、これまでどおり各キーがプロファイルで、`properties` もプロファイル名にできます。`/1`、`/2`、`/3` の `audit`、`concepts`、`cases` は既存 API で読めます。

## 分野横断の Taxonomy と Topology

TaxOntOy の意味分類と ONTO の関係別グラフ操作に、TopOntoLogy の既存
`summarize` / `compare_graphs` を組み合わせる。対象は CI に限らず、
検証機能、科学データ、文書構造などの概念階層や依存グラフである。

例えば上位概念 A が B と C に分かれ、両方が同じ下位概念 D を持つ
ダイヤモンド構造は、頂点 4、辺 4、弱連結成分 1、深さ 2 である。
無向の独立閉路数 E − V + C = 1 でも、有向閉路がなければ
階層の循環違反ではない。共有下位概念を複製せず、意味のある複数の
経路と誤った有向循環を区別する。これらの値は模式入力の手計算値であり、
実測 CI や機能重複の証明ではない。

分類ごとの指標を用い、実行依存の循環を階層の循環として扱わない。
`multiple_sources` は直接入辺の異なる始点が複数ある節点であり、
意味上の重複や推移閉包を断定しない。`depth` は辺数による構造の深さで、
実行時間を使ったクリティカルパスとは異なる。全体の `spof` は
渡されたグラフの構造指標なので、関係ごとの影響分析では対象の辺を
明示的に選んで渡す。実行の成功・失敗や資源制約は別の証跡で検証する。

既存テストは正規 TaxOntOy の `otl-relations.toon` を読んで、
共有下位概念、依存循環の分離、関係名の変化による分類別の構造差を
`summarize` / `compare_graphs` で確認する。独自分類表、実行器、描画器は
追加しない。表示は ascii_artist / DRAgoWing / RenderMarket に委譲できる。

## 出力

どの出力にもツール名と版、入力したグラフと分類表のパス、それぞれの sha256 が入ります。比較では左右の両方を記録します。Mermaid では図の先頭コメントです。

JSON はキー順を固定した一つの文書です。`--format canonical` と `--format json` は同じバイト列で、`--json` は `--format json` の省略です。既定は json です。`--format text` は同じ内容の行です。

`--format mermaid --class 分類名` は、その分類の辺だけを DRAgoWing の `graph_mermaid`（`topolib/relation_mermaid.py` に固定版）で描きます。

`--compare 別のグラフ` は、同じ分類表と同じプロファイルで二つのグラフを比べ、差分は右から左を引いた値です。`--class 左 --compare-class 右` は、一つのグラフの二つの分類を比べます。

`--anomalies` は、分類ごとと関係ごとに、ノードの入次数・出次数・合計次数・弱連結成分の大きさ・根からの最長路を集め、平均から 1σ、2σ、3σ を超えるものを帯として返します。ちょうど kσ の点はその帯には入れません。3 点未満、または分散が 0 のときは割らずに `not applicable` です。閉路のある範囲では深さの帯も `not applicable` です。同じ偏差の並びは `(型名, 文字列化した値)` で決めます。

分類の境界を動かすときは、右の分類から左の分類を引きます。`--boundary 別の分類表` はもう一つの表と比べます。`--merge 分類 --merge 分類 --into 新しい分類` は二つの分類を一つにまとめ、`--split 分類 --assign 関係=分類` は指定した関係を別の分類へ移します。`--assign` は繰り返して複数の関係を移せます。どちらの出自にもグラフと分類表のパスと sha256 が入り、まとめ方や分割は `mapping` に残します。

ノード ID は JSON の型のまま集計します。数値の `1` と文字列の `"1"` は別の頂点です。弱連結成分の起点や並びは `(型名, 文字列化した値)` で決め、比較できない型が混ざっても落ちません。`--format text` と Mermaid では表示のために文字列化します。同じ表示になる ID が複数あるとき、Mermaid の枠ラベルでも文字列以外を `型名:値` と書いて区別します（名前が重複しない節は、そのまま出します）。JSON では元の型のまま出します。

辺に `kind` も `relation` もないときは、トレースバックではなく `ValueError` を標準エラーに出して終了コード 1 で終わります。

### 回帰用JSONの保管と更新

`tests/expected/` は、決定的な出力を fixture から再生成したものです。
12個のJSON原本は `tests/expected/archive/` の単一TARをCCCCで圧縮した `.ccz` と
`manifest.json` にのみ保管し、テストとCIはそこから期待値を読みます。
`scripts/expected_json.py` が外側CCZ、復元TAR、全memberのサイズとSHA-256を照合し、
欠落・破損・未宣言memberがあれば失敗します。原本へのフォールバックはありません。
格納先はmanifestと指定CCZの通常ファイル2個だけとし、余剰ファイル・ディレクトリや
manifestのsymlinkも拒否します。全memberのサイズは非負の整数に限定し、
読み出していないmemberの小数・真偽値なども拒否します。
再生成検査では12個の期待値を一括取得し、CCZの読み込み・復元とTARの全member走査を各1回に集約します。
外側CCZのSHA-256・容量を照合した私有スナップショットをそのまま復元し、検証済みTARのbytesを直接走査します。一時TARの生成は不要です。
単一member取得も同じ `archive_read_many` 経路を使います。処理をまたぐ永続メモリキャッシュは
持たないため、次の呼び出しで破損したarchiveがあれば再検査で拒否します。
全memberのSHA-256・Git blob IDをmanifestと照合し、既存の `regenerate` は
CLIの再生成結果と復元した原本の全バイトを照合します。旧個別ファイルは
[削除直前の固定版](https://github.com/myon-bioinformatics/TopOntoLogy/tree/3ec9be5326c504ee48a5660dac640e1caee9814a/tests/expected)
または現行アーカイブの `read_expected_bytes` から取得できます。
`hierarchy.mmd` は従来どおり比較します。

初期コーパスの出自は TopOntoLogy `3f4e4573f5bda9b71d634d4ea5aa8613477cf656`、
圧縮・検証APIの提供元は CaChereCyCle `e3b820ce85185a5aaac672e4919daf8a05eb9f61` です。
提供元のソースとライセンスの固定情報は `vendor.lock.json` に記録しています。
CCCCはこのテスト／CI経路でのみ使用します。ヘルパーとCIモジュールは既存
`cli_args.load_vendored` に固有名と実ファイルを渡して読み込み、別リポジトリの
同名 `scripts` モジュールとの取り違えを避けます。固有名が別のソースに
占有されている場合も、黙って使い続けず拒否します。

期待値を更新するときは、一時原本とarchive／manifestを一組としてレビューします。

1. 対象JSON原本だけを一時ディレクトリへ集めます。`tests/expected/` 全体を
   packすると既存archiveやMermaidも含まれるため、そのまま入力しません。
2. 固定版CCCCの `archive_pack` でTARを作り、TARのSHA-256をキーに
   `BinaryCache` へ格納します。圧縮やTAR処理をこちらで再実装しません。
3. 実際の入力コミットと各原本のサイズ・SHA-256・Git blob ID、TARとCCZの
   サイズ・SHA-256をmanifestに記録し、2つの格納ファイルを同時に更新します。
   個別JSONをリポジトリへ追加し直さず、レビュー時だけ一時原本を使います。
   メンバー名を変える場合は `EXPECTED_NAMES` と実際の呼び出し側も更新します。
   CCCCの初期コーパス用固定テストは、将来変更された期待値の生成器ではありません。
4. 既存CIの `coverage`、`inference`、`regenerate`、`taxontoy-table` を実行します。
   `regenerate` は同じCLIコマンドを実行して期待値との全バイト一致を確認する検査で、
   期待値やmanifestを自動で書き換えません。

## OnTautoLogy のグラフ手続き

閉路の基底、往復の畳み込み、単一故障点、集合被覆、ピンの遅れは OnTautoLogy の `tautolib/ontautology_graphs.py` を呼びます。アルゴリズムはこちらでは書きません。端点や関係名が空でない文字列でない辺が一つでもあるときは、その呼び出しをせず、数値の `1` と文字列の `"1"` を同じ頂点にしません。

`direction` が `mutual` または `undirected` の往復は `collapse_reciprocal` で畳みます。落とされた辺と、残った逆向きを `collapsed_edges` に残します。`forward` と `directed`、表に無い関係、`schema` の無い表は畳みません。分類の指標と `cycle_basis` と `spof` は畳んだあとの辺で計算します。

分類ごとの `cycle_basis` は `cycle_basis` の無向な基本閉路です。各閉路は元の辺と関係ラベルを持ちます。`independent_cycles` は E − V + C で、基底の本数と一致します。

`spof` は `single_points_of_failure` です。根は入る辺の無い端点です。閉路だけで根が無いとき、または端点が文字列でないときは `not applicable` です。関節点と、根から届かなくなるノード数の順位を返します。

`siblings_cover` は、`SIBLINGS` のパスをすべて覆う子の最小集合です。`set_cover_min` の結果で、`deps` の文書にも入ります。同点のときは OnTautoLogy が選んだ並びです。

グラフに `first_parent`（先端から根への `{sha, parents}` の配列）があり、辺に `pinned` があるとき、`first_parent_lag` の `commits` と `merges` をその辺の `lag` にします。出力の `pin_lag` はそれを並べたものです。vendor-lock では、文書に `first_parent` があるときだけ各ファイルの `commit` をピンとして読みます。鎖に無い SHA はエラーです。git には問い合わせません。

`--format text` と `--format json`（`--json`）のどちらにも、これらの欄が出ます。

`properties` は、分類表が宣言した性質が成り立つかを、畳む前の辺で調べます。`acyclic` は OnTautoLogy の `directed_cycle_witness`（最短の有向閉路、なければ成り立つ）、`transitive` は `transitivity_witness`（弦 `a→c` が欠けた `a→b→c`）です。`symmetric` と `inverse_of` は、逆向きが無い辺を一つ出します。`disjoint_with` は、両方の関係に現れる端点を一つと、それぞれの関係からその端点に触れる辺を一本ずつ出します。端点や関係名が空でない文字列でないときは、`acyclic` と `transitive` は `not applicable` で、`1` と `"1"` はまとめません。

```sh
python -S topontology.py properties audit.json concepts
python -S topontology.py properties audit.json concepts --baseline before.json
python -S topontology.py properties audit.json concepts --baseline-report earlier.json --fail-on-regression
python -S topontology.py properties audit.json concepts --format mermaid --class hierarchy --property acyclic
```

`--baseline` は同じ分類表の別グラフ、`--baseline-report` は以前の `properties` の JSON です。成り立っていた性質が崩れたものは `regressed`、崩れていたものが成り立つようになったものは `recovered` です。`--fail-on-regression` は `regressed` が空でないとき終了コード 1 で、文書は標準出力に残します。回復だけでは失敗しません。`--format text`、`--format json`、`--json` は同じ内容です。証拠があるときだけ `--format mermaid` でその部分グラフを描けます。

## 入口

Python API は `from topontology import summarize`、CLI は `topontology.py` を使用します。OnTautoLogy の wave-relations も正規 CLI を呼び出します。互換用の再公開モジュールは置きません。

## テスト

[関係の性質と反例の形式検証](docs/formal-verification.md)では、対称性・逆関係・
端点集合の非交差と、実装が採用する推移性の条件を Lean で記述します。
実際の判定と反例は、独立した有限関係の演算と照合します。

```sh
uv run --no-project python -S -m unittest discover -s tests -v
```

通常 CI は最新の Python 3.x で native JUnit を生成する pytest の全テストを一度だけ実行します（✅ 3.12 は SHA 照合で確認済み ／ 🧪 実装とテストは最新の 3.x ／ ⭐ 推奨: 最新の 3.x）。同じ実行で、子プロセスの CLI も含めて TopOntoLogy が所有する `topontology.py` と `topolib/` の文と枝を測り、実行 + 除外 + 未実行が全体と一致し、未実行が 0、除外が 0 であることを確認します。提供元の写し（`vendor/`）は測定の対象外で、利用側では写しの同一性（`vendor.lock.json`）、実 CLI、移設・削除の検査を維持します。ONTO・TaxOntOy・OnTautoLogy の版は `vendor.lock.json` の各行（commit・blob・sha256）が示します。環境変数を渡さない実行でも同じように動くことを確認します。pytest は依存にしていません。直下の `conftest.py` は、生成物とテスト入力の `TaxOntOy/` を収集から外すだけです。ツールの版は 0.9.0 です。

定期 follow-main は、写しを各提供元の main へ更新した候補の追跡済みファイルだけを一時ディレクトリへ複製し、
既存のテスト選択と cli_args の pytest コマンドで一度だけ検証して、native JUnit を一時作業ディレクトリの外へ残します。
提供元はすべて候補の `vendor/` に入っているので、候補の隣には何も取得しません（依存の checkout を選んで照合する仕組みは廃止）。
通常 CI の JUnit はイベント SHA、候補の JUnit は親の `tested-commit-sha` が示す実際の候補 SHA として別に収集します。
候補 SHA が不明な場合やセットアップで XML が生成できなかった場合は、推測で通常 CI の証跡を代用せず、既存の失敗申し送りを使います。

### グラフ X-ray の到達可能性比較

ONTO の固定の写しを使う再現実験（標準ライブラリのみ、既存の CCCC vendor を再利用）:

```sh
python -S -B scripts/graph_xray_experiment.py --steps 6 12 64 --repeats 7
```

SSIS の `compare_waveforms()` と SakAnalytics の割合・対応標本集計も使う場合は、
それぞれの checkout を PYTHONPATH に明示して `--sibling-metrics` を付ける。
出力は環境、ケース別、ステップ別集計の JSONL。欠損した任意プロバイダーは
明示指定時にエラーとなり、通常の CI に新たな checkout は不要。

正解は ONTO `Graph.traverse()` による発信源別の到達先の増減であり、任意の辺変更
やエネルギー異常そのものとは異なる。総量波形、既存の合算エネルギー比検出器、
発信源別の波形到達集合、同じ深さ制限の厳密探索を比較する。
総量は減衰率の累乗になり、到達情報を含まない。深さ制限、丸めによる消失、
到達遅延、迂回路、増加のみ、発信源入れ替え、閉路、方向、無関係な辺変更、空グラフを含める。
合算検出器の hotspot は到達性の誤検出でもエネルギー異常としては有効なことがある。

容量は設定・発信源・両側のスナップショットを含む UTF-8 JSON と CCCC の CCZ
（ヘッダー込み）を比較し、SHA-256 と長さを照合して完全復元を確認する。
処理時間はグラフ構築から比較までの反復中央値・最小・最大、および既に
復号済みのスナップショット比較、別計測の CCZ 書き込み・検証付き復元。
合算検出器には公開済みキャッシュ比較 API がないため、その時間は null。
圧縮された結果は元のグラフの可逆表現ではなく、到達集合などの比較用表現である。
固定の合成コーパスの結果であり、実運用の速度や検出率を保証しない。

既存の pytest/coverage ジョブでは、3反復の計測値と件数・容量を
`GRAPH_XRAY_EVIDENCE` としてログに出す（JUnit の property にも残る）。速度の合否判定には使わない。
coverage 計測中の時間と、明示実行した計測時間は区別する。

### 厳密到達集合の3方式

`topolib.graph_xray.ReachabilityCache` は ONTO の厳密探索を使う。
波形解析とは分離し、同じ発信源別到達集合を CCCC の CCZ に保存する。

```python
from topolib.graph_xray import ReachabilityCache

cache = ReachabilityCache(".reachability-cache")  # CCCC 永続
# cache = ReachabilityCache(memory_entries=16)   # プロセス内 LRU
# cache = ReachabilityCache()                    # 保存せず直接探索
report = cache.compare([("A", "B"), ("B", "C")], [("A", "B")], ["A"])
assert report["lost"] == [("A", "C")]
assert report["gained"] == []
```

キーは正規化した辺対の SHA-256、発信源集合、方向、深さ上限、
固定述語、スキーマ、実際に import した ONTO ソースの SHA-256 に依存する。
辺の順序・重複は厳密到達集合に影響しない。無関係な辺の変更でも保守的に再計算する。
最大深さは既定で無制限。これは重み付き・型付き多重グラフの一般キャッシュではなく、
X-ray と同じ辺対射影の到達集合キャッシュである。

1キー1 CCZ。初回は ONTO で計算して保存し、既知の SHA-256 と長さで復元照合する。
再利用時は CCCC がキー・長さ・内容 SHA-256 を検査し、アダプタが
要求キー・発信源・到達先の形と範囲を照合する。破損はエラーであり黙って再計算しない。
ローカルの信頼済みディレクトリ専用で、攻撃者による整合した偽造を検出する
独立チェックポイントではない。ONTO 更新後は新しいインスタンスを作る。
保存先・寿命・掃除は呼び出し側が管理する。

引数なしは直接探索、`memory_entries=N` は標準 `functools.lru_cache` の最大 N 件、
ディレクトリ指定は永続 CCZ。メモリと永続は同時指定しない。全方式で同じ要求キー、
厳密到達集合、差分を返し、`cache_mode` と `cache_hit` で実際の経路を示す。
メモリには不変の入力集合・順序付き到達先・到達先集合を置く。
差分比較では集合を作り直さず、返すリストは毎回別物にする。
`compare(..., include_snapshots=False)` は全到達リストだけを省き、
要求キー・キャッシュ状態・完全な増減差分・異常判定を残す。
永続キャッシュでも同じ検証を行い、破損は拒否する。
集合の再利用には追加の常駐メモリが必要である。
件数上限はバイト上限や RSS の保証ではない。ONTO ソースの更新後は Python を再起動する。
選択は明示的とし、グラフサイズだけで自動的な高速化を保証しない。

```sh
python -S -B scripts/graph_xray_experiment.py --steps 6 --repeats 7 --reachability-cache
```

追加 JSONL は bare BFS と同じ API の直接・メモリ・永続の初回と反復時間、
CCZ ファイル数・総バイト数を報告する。入力正規化、キー生成、復元、差分を含む。
15 合成ケースに加え、128/1024/4096 辺の鎖で発信源 1/16 個を比較する。
全到達リスト付きと差分のみの反復時間・JSON UTF-8 出力容量も同じ入力で比較する。
既存 CI は `REACHABILITY_STRATEGY_EVIDENCE` と `REACHABILITY_SCALE_EVIDENCE` を出す。
coverage 下の時間を本番速度の保証にはしない。速度の合否閾値は置かない。
メモリ常駐量と RSS は未計測。小グラフでは再探索の方が速い場合がある。

#### 部分変更時の厳密な再探索

```python
report = cache.compare(ref_edges, obs_edges, sources,
                       incremental=True, include_snapshots=False)
```

基準の発信源別到達集合を既存の方式で取得し、辺集合の対称差から変更された辺の始点を集める。
有向グラフでは始点、無向グラフでは両端点を対象とする。
発信源自身または基準到達集合に変更始点がある場合だけ、観測グラフを ONTO で再探索する。
新たな経路の最初の追加辺・失われた経路の最初の削除辺より前の経路は基準に存在するため、
それらの始点に到達できなかった発信源の到達集合は変わらない。
深さ制限がある場合も保守的に再探索する。深さ 0 の到達集合は常に空である。

`incremental` に変更辺数、再探索・再利用した発信源 ID を返す。
再探索した発信源の中にも結果が同じものはあり得る。変更が無関係なら再探索は 0 件。
観測スナップショットは保存せず、観測キャッシュも読まない。
観測を何度も比較したり次の基準として保存したりする場合は通常の比較または
`snapshot()` を選ぶ。基準の永続キャッシュは従来通り検証する。

実験の `--reachability-cache` は 16 個の独立した鎖、計 128/1024/4096 辺について、
1 発信源分だけを切断する場合と全発信源分を切断する場合の処理時間を比較する。
各試行で基準を事前にメモリ LRU に入れ、未保存の観測への通常比較と部分再探索を計測する。
通常比較は観測を保存し、部分再探索は保存しないという契約の違いを含む。
既存 CI の `REACHABILITY_INCREMENTAL_EVIDENCE` は再探索・再利用数と
3 反復の時間を出す。速度は合否条件としない。


## 計算トポロジー・位相的データ解析（TDA）

`topolib.topology` は有限単体複体の小規模参照実装で、汎用グラフ演算は
引き続き ONTO が担当します。F₂ の境界・余境界・持続性に共通する
ビット集合の列簡約だけを専門側に置きます。

| 分類 | Python API | 契約 |
| --- | --- | --- |
| 構造不変量 | `homology` | Betti 数・Euler 標数・単体数 |
| 位相的構造 | `homology`, `cohomology` | F₂ のサイクル・コサイクル代表元 |
| 高次接続構造 | `simplicial_complex`, `clique_complex` | 下方閉包、明示した無向単純投影 |
| 多尺度分析 | `filtration`, `vietoris_rips` | 面の誕生順、ユークリッド距離の閾値 |
| 持続性分析 | `persistent_homology` | 誕生・消滅、半開区間、無限は null |
| 時系列構造分析 | `zigzag_persistence` | 包含・逆包含、包括的な時点番号の区間 |
| 位相的類似度 | `bottleneck_distance`, `wasserstein_distance` | 次元別の図、L∞ ground metric、対角への対応 |
| 構造の抽象化 | `mapper`, `reeb_graph` | グラフ上の pullback/nerve、有限単体複体上の区分線形スカラー |

```python
from itertools import combinations
from topolib.topology import homology, persistent_homology, zigzag_persistence

ring = list(combinations("abc", 2))
disk = [("a", "b", "c")]
assert homology(ring)["betti"] == [1, 1]
assert homology(disk)["betti"] == [1, 0, 0]
assert homology(list(combinations("abcd", 3)))["betti"] == [1, 0, 1]

rows = [((v,), 0) for v in "abc"] + [(e, 1) for e in ring] + [(disk[0], 2)]
diagram = persistent_homology(rows)
zigzag = zigzag_persistence([ring, disk, ring])
```

三角閉路は辺だけなら穴 1、面を明示すると穴 0 です。クリーク複体は
面の存在を**構成規則として仮定する**ので、関係が三つあるだけで実際の面や
因果関係が観測されたことにはなりません。向きと並行関係はクリーク投影で
失われるので、元の証拠は ONTO の typed graph/occurrence API に保持します。

Rips の radius は最大辺長です。H₂ の消滅には 3 単体まで必要であり、
切り詰めた複体で無限とされたバーは元空間の無限持続を意味しません。
Zigzag は各隣接複体が包含可能な有限列の一般化ランクを厳密に求め、
Möbius 反転で区間を復元します。追加と削除が同時に起きる観測には
交差または和集合の中間点を呼び出し側が明示します。単なる Betti 時系列を
Zigzag バーコードと呼びません。

図の距離は同じホモロジー次元ごとに比較します。無限バーの数が異なると
距離は infinity（Python の math.inf）です。Wasserstein の次数は 1–16 の
整数、元の浮動小数点値から有理数で費用を作り ONTO の整数最小費用
マッチングを使い、最後の根だけ浮動小数点に丸めます。
Mapper は明示された閉区間被覆の誘導部分グラフの連結成分から実際の
共通頂点で nerve を作る離散版です。Reeb は有限単体複体上の区分線形
スカラーのレベル集合と区間内の連結を求め、平行辺を保持します。

単体数（既定 2048、Zigzag は各時点 512）、Rips 点数 256、
Zigzag 時点数 12、距離比較の総バー数 64 の明示的な予算を設けています。
未対応は整数係数のねじれ・一般の係数体・多パラメータ持続性・
大規模最適化・GUDHI 互換性・実運用性能です。標準ライブラリと既存 ONTO
以外の依存、CLI、ワークフローは増やしません。

参考: [GUDHI](https://gudhi.inria.fr/doc/latest/),
[Generalized rank invariant and zigzag persistence](https://doi.org/10.1007/s00454-023-00584-z)。
