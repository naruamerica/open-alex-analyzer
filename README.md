# Research Intelligence Platform
**Academic Publishing & Bibliometric Analysis System**

OpenAlex REST API を中核とし、学術ジャーナルの編集・運営戦略、研究動向の把握、書誌計量分析、競合ジャーナル分析、ネットワーク分析、PDF/Excel 総合戦略レポート出力を一元的に行える Streamlit Web アプリケーションです。

## クイックスタート（Windows ローカル実行）

1. 依存パッケージのインストール（初回のみ）:
   ```powershell
   python -m pip install -r requirements.txt
   ```
2. アプリの起動:
   - `run_app.bat` をダブルクリック、または PowerShell で:
   ```powershell
   python -m streamlit run app.py
   ```
3. OpenAlex API キーの設定（推奨）:
   - [OpenAlex](https://openalex.org) で無料アカウントを作成し、Settings → API key を発行。
   - `.env` ファイル（`.env.example` をコピー）に `OPENALEX_API_KEY=...` を記載するか、アプリ内 `05. Data Management > API Settings` から設定してください。

## 実装済み機能（Phase 1〜6 全25画面）

- **Dashboard**: 取得済み実データKPI・年別出版推移・主要トピック・被引用上位論文・取得ログ
- **01. Journal Intelligence**: Journal Analysis / Journal Benchmarking / Journal Topic Positioning / Citation Flow
- **02. Research Intelligence**: Hot Paper Finder / Research Trend Detector (Keyword, TF-IDF, NMF, LDA, Burst, Topic Evolution) / Emerging Research Topics / Topic Analysis
- **03. Bibliometric Analysis**: Author Analysis / Institution Analysis / Country Analysis (Full & Fractional Counting) / Citation Analysis (OpenAlex FWCI + Dataset-Relative CI) / Co-authorship Network / Citation Network
- **04. Editorial Intelligence**: Research Gap Finder / Special Issue Planner / Author & Institution Discovery / Research Alert / Journal Strategy Report (PDF & Excel)
- **05. Data Management**: Data Acquisition / Search History / Data Cache / Export Center / API Settings

## テスト実行

```powershell
python -m pytest -v
```
