<!-- SPDX-License-Identifier: GPL-3.0-or-later -->
# 都道府県別（小分け）地図ビルドガイド (`tools/prefecture-maps`)

TrailPocket 向けに 都道府県別（東京の島を分けた 48 件）の Mapsforge `.map` を生成するパイプラインです。

## 設計上の必須仕様

1. **境界バッファ（約 4 km の重なり）**
   - 隣接県との境界を外側 4 km 拡張した `.poly` を生成し、`osmium extract --strategy=complete_ways` で切り出します。
   - 隣接 2 県の `.map` を同時導入することで、県境をまたぐ道路グラフが途中で途切れず経路探索できます。
   - ルーター側の重複エッジ統合と県境テストは `app/src/test/.../RoadGraphRouterTest.java` に実装済みです。
2. **データ日付と ODbL 帰属のファイル内埋め込み**
   - `osmosis --mapfile-writer` の `comment` に `Data date: YYYY-MM-DD | © OpenStreetMap contributors (ODbL 1.0)` を書き込みます。
   - アプリの「オフライン地図・データ管理」画面およびライセンス画面でデータ日付がそのまま表示されます。
3. **Geofabrik ガイドライン準拠（謙虚な取得）**
   - 県ごとにダウンロードせず、**単一の `japan-latest.osm.pbf` のみをキャッシュ前提**で取得します。
   - 明示的な `User-Agent`、HTTP リダイレクト追従、`ETag` / `If-Modified-Since` による条件付きリクエスト（304 時は再取得なし）、ローカル TTL（デフォルト 24 時間）を備えています。
4. **チェックサムと旧版リリース整理**
   - `collect` が全県の `.map` をそろえて SHA-256 を確かめ、`SHA256SUMS.txt` と `manifest.json` を書きます。
   - GitHub Actions（`drawerdev/trailpocket-maps` の `.github/workflows/build-prefecture-maps.yml`）は手動実行（`workflow_dispatch`・**不定期更新**）です。`publish` を選び、全県を作ったときだけ、新しいタグ `maps-<データの日付>-<run_number>` を下書きで上げ、大きさを照らしてから latest にします。前の版を 1 つ残し、それより古い `maps-*` は消します。
5. **地図に入れる場所の種類（`tag-mapping.xml`）**
   - 初期設定の一覧にはコンビニ、ドラッグストア、診療所などが無く、検索に出ません。`TRAILPOCKET` と書いた 2 か所で足しています。
   - アプリのカテゴリー（`SpotlightProfile.java`）に種類を足すときは、ここにも足します。

6. **海と陸**
   - 抽出した PBF には海の形が無いので、陸の多角形（osmdata.openstreetmap.de の `land-polygons-split-4326`）から、`land_osm.py` が海（`natural=sea`）と陸（`natural=nosea`）を作って足します。陸の中の穴は数えて知らせるだけです。

## 使い方

必要な物: Python 3.10 以上（標準ライブラリだけ）。`prepare` は `osmium` と `ogr2ogr`、`build` はそれに `osmosis` と mapsforge-map-writer が要ります。

```bash
cd tools/prefecture-maps
python3 build_prefectures.py prepare                 # 元データを 1 回落とし、source/ を作る
python3 build_prefectures.py build --code 13         # 1 県を dist/ に作る（検査つき）
python3 build_prefectures.py build --code 13 --dry-run   # 範囲とコマンドを出すだけ
python3 build_prefectures.py verify dist/13_tokyo.map
python3 build_prefectures.py collect dist --codes 13,14
python3 build_prefectures.py app-list dist/manifest.json   # アプリの一覧 prefectures.tsv を作り直す
python3 -X utf8 test_build.py                        # テスト（外の道具は不要）
```
