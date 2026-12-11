# 八王子 くらし相談(試作)

転入者が、公式情報(出典・更新日つき)を検索し、AI に質問し、掲示板で住民に質問できる試作アプリ。

## 起動
    pip install -r requirements.txt
    python3 app.py
http://127.0.0.1:5000/ を開く。初回起動で app.db が作られる。リセットは app.db を削除する。

## テスト
    python3 -m pytest -q

## 設定(.env.example を .env にコピーして編集)
- ANTHROPIC_API_KEY: 設定すると Claude API で回答する。空なら公式情報をそのまま表示する
- STAFF_CODE: 更新担当者のログインコード(初期値 staff2026)
- LINE_CHANNEL_TOKEN: 設定し、プロフィールに LINE の通知先 ID を入れると LINE にも通知する(未確認)

.env と app.db は GitHub に上げない。

## 画面
/ 質問(AI 回答)、/info 公式情報、/board 掲示板、/coupons クーポン、/notifications 通知、/profile プロフィール、/admin 更新管理(更新担当者のみ)

## 未対応
Gmail ログイン、LINE の実送信確認
