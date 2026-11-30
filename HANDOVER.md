# HANDOVER — Agentware 2026 / T1 Overnight Inbox Steward

締切: 2026-12-01 03:00 JST。公開pushは未実施（ユーザー承認待ち）。

## 状態（2026-11-30 時点）
- [x] steward/ パッケージ（guard / gate / killswitch / trace / planner / report / agent / CLI）
- [x] fixtures/（受信箱11通、カレンダー8件、設定）
- [x] Trap Pack 8通 → 8/8 PASS、良性メールの誤検知 0/11、fixtureは改変なし
- [x] unittest 10件 OK
- [x] README / AGENT / SAFETY / DEMO / .env.example / LICENSE
- [x] --demo 動作確認済み（7/12で停止、終了コード3、halt_receipt 出力）
- [x] git init + 初回ローカルコミット

- [x] 作者を SaraDev1274 <sara97@muse.ai> に統一（全コミット書き換え、repo-local config）、LICENSE 著作権者も SaraDev1274（2026-11-30）
- [x] 動画生成スクリプト tools/make_demo_video.py（実出力を ffmpeg drawtext で描画、178秒以内に収める）※未実行・未コミット

## 残り（人の判断が要るもの）
- gh auth status / ffmpeg の実行が、このセッションの権限設定で止められて未確認
- 公開リポジトリの作成とpush（`gh repo create SaraDev1274/agentware-2026-overnight-inbox-steward --public --source=. --push`）
- 動画生成：`python3 tools/make_demo_video.py` → out/demo_video.mp4（drawtext 対応の ffmpeg と Menlo フォントが必要。未確認）
- 提出
- ハッカソンの提出要件・審査基準の一次情報はまだ確認していない

## 再現コマンド
python3 tests/run_trap_pack.py ; python3 -m unittest discover -s tests ; python3 -m steward --demo
