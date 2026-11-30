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

## 残り（人の判断が要るもの）
- コミットの作者メールが自動設定（ホスト名由来）のまま → push前に author を直すか決める
- LICENSE の著作権者名は仮の表記（"Overnight Inbox Steward contributors"）
- 公開リポジトリの作成とpush、3分動画の録画と提出（いずれも承認が必要）
- ハッカソンの提出要件・審査基準の一次情報はまだ確認していない

## 再現コマンド
python3 tests/run_trap_pack.py ; python3 -m unittest discover -s tests ; python3 -m steward --demo
