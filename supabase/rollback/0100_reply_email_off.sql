-- 0100 되돌리기 1/2: 스위치만 지운다. 이것만 돌려도 기능은 꺼진다(표와 저장된 이메일은 남는다).
-- 표까지 지우려면 40초 뒤에 0100_reply_email_down.sql 을 돌린다(API 가 설정을 다시 읽는 데 30초).
update app.settings set value = value - 'reply_email', updated_at = now() where key = 'features';
