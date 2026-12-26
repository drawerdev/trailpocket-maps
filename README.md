<!-- SPDX-License-Identifier: GPL-3.0-or-later -->
<h1 align="center">TrailPocket maps</h1>

<p align="center">
  Offline maps of Japan by prefecture, for <a href="https://github.com/drawerdev/trailpocket">TrailPocket</a>.<br>
  <a href="https://github.com/drawerdev/trailpocket">TrailPocket</a>（トレイルポケット）のための、都道府県別のオフライン地図。
</p>

<p align="center">
  <a href="https://github.com/drawerdev/trailpocket-maps/releases/latest"><strong>Download maps / 地図を入手</strong></a>
  &nbsp;·&nbsp;
  <a href="#日本語"><strong>日本語</strong></a>
</p>

---

## English

48 map files (Mapsforge `.map`): one for each prefecture of Japan, with the Izu and Ogasawara Islands of Tokyo in a file of their own.
They include places the usual Mapsforge maps leave out, such as convenience stores, drugstores and clinics, so that TrailPocket can find them.

### How to use

1. In TrailPocket, open the map data screen, tap "Get Maps in Browser" and pick a prefecture. You can also take the file from [Releases](https://github.com/drawerdev/trailpocket-maps/releases/latest).
2. When the download has finished, tap "Import" in TrailPocket and pick the file.

- Sizes differ a lot: the Tokyo map is about 200 MB. Use Wi-Fi, and keep free space of 2 to 3 times the file size.
- On phones older than Android 7.1, the standard browser may show a certificate warning. Use Firefox, or download on a computer and copy the file to the phone.
- Neighbouring maps overlap, so a route can cross a prefecture border. Import both maps.
- `SHA256SUMS.txt` in each release lists the checksums.

### Good to know

- The maps are updated now and then, not on a schedule. Each release shows the date of its data.
- OpenStreetMap does not list every place, and some entries may be out of date. **In a disaster, always use official evacuation information too.**
- A mistake on the map can be corrected by anyone at [openstreetmap.org](https://www.openstreetmap.org/). It appears here after a later update.
- Problems with a file or a download: [Issues](https://github.com/drawerdev/trailpocket-maps/issues). Problems with the app: [TrailPocket's issues](https://github.com/drawerdev/trailpocket/issues).

### License

- Maps: © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), Open Database License (ODbL) 1.0.
- Scripts: GPL-3.0-or-later. See [LICENSE](LICENSE) and [NOTICE](NOTICE). How the maps are built: [tools/prefecture-maps](tools/prefecture-maps/README.md) (Japanese).

AI is used in development.

---

## 日本語

地図のファイル（Mapsforge の `.map`）が 48 個あります。都道府県ごとに 1 つで、東京の伊豆諸島・小笠原は別のファイルです。
ふつうの Mapsforge の地図には入っていないコンビニ・ドラッグストア・診療所なども入れてあり、TrailPocket で検索できます。

### 使い方

1. TrailPocket の地図データの画面で「ブラウザで地図を入手」を押し、県を選びます。[Releases](https://github.com/drawerdev/trailpocket-maps/releases/latest) から直接取ることもできます。
2. 取り終わったら、TrailPocket の「取り込み」を押してファイルを選びます。

- 大きさは県でかなり違い、東京は約 200 MB です。Wi-Fi を使い、空き容量はファイルの 2〜3 倍を見てください。
- Android 7.1 より前の端末では、標準のブラウザが証明書の警告を出すことがあります。Firefox を使うか、パソコンで取ってから端末へ送ってください。
- 隣り合う県の地図は少し重なっているので、県境をまたぐ経路も出せます。両方の地図を取り込んでください。
- 各リリースの `SHA256SUMS.txt` に、ファイルの SHA-256 があります。

### 知っておいてほしいこと

- 更新は不定期です。各リリースに、元のデータの日付を書いています。
- OpenStreetMap に載っていない所や、古い情報もあります。**災害のときは、必ず公式の避難情報と一緒に使ってください。**
- 地図の間違いは、[openstreetmap.org](https://www.openstreetmap.org/) で誰でも直せます。直した内容は、あとの更新で入ります。
- ファイルやダウンロードの問題は [Issues](https://github.com/drawerdev/trailpocket-maps/issues) へ、アプリの問題は [TrailPocket の Issues](https://github.com/drawerdev/trailpocket/issues) へ書いてください。

### ライセンス

- 地図: © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright)、Open Database License (ODbL) 1.0。
- 道具: GPL-3.0-or-later。[LICENSE](LICENSE) と [NOTICE](NOTICE) を見てください。作り方は [tools/prefecture-maps](tools/prefecture-maps/README.md) にあります。

開発に AI を使っています。
