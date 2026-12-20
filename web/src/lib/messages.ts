import { createTranslator } from "next-intl";
export const dict: Record<string, string[]> = {
  ko: [
    "위급하면",
    "먼저 신고하세요",
    "무슨 일이 있나요?",
    "익명으로 생활 불편을 받아요. 24시간 안에 회신하는 것이 목표예요. 정식 답변이 필요하면 120에 내 주세요",
    "민원 내용",
    "이름·연락처는 쓰지 않아도 됩니다.",
    "전화번호 등은 자동으로 가립니다.",
    "상생지원단이 이름을 발견하면 직접 가립니다.",
    "보내기",
    "다시 보내기",
    "접수 중",
    "접수증",
    "까지 회신을 드립니다",
    "내 민원 보기",
    "주소 복사",
    "이 화면을 캡처하거나 주소를 저장해 두세요",
  ],
  en: [
    "Emergency? Call",
    "first",
    "What happened?",
    "We take anonymous reports of everyday problems. Our goal is to reply within 24 hours. If you need an official answer, please submit it to 120.",
    "Report",
    "Your name and contact details are optional.",
    "We automatically hide phone numbers.",
    "The Coexistence Support Team hides any names they spot.",
    "Send",
    "Retry",
    "Sending",
    "Receipt",
    " · Reply deadline",
    "View my report",
    "Copy link",
    "Save the link or take a screenshot.",
  ],
  zh: [
    "紧急情况请拨打",
    "优先报警",
    "发生了什么事？",
    "匿名受理生活不便。目标是24小时内回复。如需正式答复，请向120提交。",
    "投诉内容",
    "无需填写姓名和联系方式。",
    "系统会自动隐藏电话号码等信息。",
    "共生支援团发现姓名后会手动遮盖。",
    "发送",
    "重试",
    "发送中",
    "回执",
    " 前回复",
    "查看投诉",
    "复制链接",
    "请截图或保存链接。",
  ],
  ja: [
    "緊急時は",
    "に電話してください",
    "何がありましたか？",
    "匿名で生活の困りごとを受け付けます。24時間以内の返信を目標にしています。正式な回答が必要な場合は120に申し出てください。",
    "内容",
    "氏名・連絡先の記入は不要です。",
    "電話番号などは自動で伏せます。",
    "氏名は共生支援団が見つけたら手作業で伏せます。",
    "送信",
    "再送",
    "送信中",
    "受付票",
    "までに返信します",
    "相談の状況を見る",
    "リンクをコピー",
    "画面またはリンクを保存してください。",
  ],
};
dict.ko.push(
  "내 민원",
  "접수",
  "열람",
  "조치",
  "회신",
  "대기",
  "회신 기한",
  "까지",
  "처리 기록",
  "회신이 왔습니다",
  "진행 안내",
  "도움이 되었나요?",
  "고맙습니다",
  "지자체 이관",
  "조치 완료",
  "회신 완료",
  "숨김",
  "점",
  "24시간 안에 회신하지 못해 지자체 이관 목록에 올렸어요.",
  "이 민원은 운영 기준에 따라 처리하지 않기로 했습니다.",
  "사람이 다쳤거나 위험하면 지금 112·119에 전화하세요",
  "데이터 출처·개인정보 안내",
  "주소를 복사했습니다",
  "내용을 써 주세요",
  "500자 안으로 써 주세요",
  "자 남음",
  "시간",
  "분 남음",
  "분 지남",
);
dict.en.push(
  "My report",
  "Received",
  "Read",
  "Action",
  "Reply",
  "Waiting",
  "Reply deadline",
  "",
  "History",
  "Reply received",
  "Progress update",
  "Was this helpful?",
  "Thank you",
  "Sent to local government",
  "Action taken",
  "Replied",
  "Closed",
  "",
  "We could not reply within 24 hours, so we added this to the local government handover list.",
  "This report was closed under our policy.",
  "If anyone is hurt or in danger, call 112 or 119 now.",
  "Data sources and privacy",
  "Link copied",
  "Please enter a report.",
  "Use up to 500 characters.",
  " characters left",
  "h",
  " min left",
  " min overdue",
);
dict.zh.push(
  "我的投诉",
  "已受理",
  "已读",
  "处理",
  "回复",
  "等待",
  "回复期限",
  "之前",
  "处理记录",
  "收到回复",
  "进度通知",
  "有帮助吗？",
  "谢谢",
  "已转交地方政府",
  "已处理",
  "已回复",
  "已关闭",
  "分",
  "未能在24小时内回复，已列入地方政府移交清单。",
  "根据规定，该投诉不予处理。",
  "如有人受伤或遇险，请立即拨打112或119。",
  "数据来源与隐私",
  "链接已复制",
  "请输入内容",
  "请控制在500字以内",
  "字剩余",
  "小时",
  "分钟后到期",
  "分钟超时",
);
dict.ja.push(
  "相談の状況",
  "受付",
  "確認",
  "対応",
  "返信",
  "待機",
  "返信期限",
  "まで",
  "履歴",
  "返信が届きました",
  "進捗のお知らせ",
  "役に立ちましたか？",
  "ありがとうございます",
  "自治体に引継ぎ",
  "対応済み",
  "返信済み",
  "終了",
  "点",
  "24時間以内に返信できなかったため、自治体への引き継ぎ一覧に載せました。",
  "運用基準により、この相談の対応を終了しました。",
  "けがや危険があれば今すぐ112・119に電話してください。",
  "データ出典・プライバシー",
  "リンクをコピーしました",
  "内容を入力してください",
  "500文字までです",
  "文字残り",
  "時間",
  "分残り",
  "分超過",
);
dict.ko.push("이름·연락처는 받지 않아요. 전화번호 등을 가린 글만 저장하고, 접수·회신을 위해 AI(분류·번역에 OpenAI 등, 해외 서버일 수 있음)에 보냅니다. 민원 글 보관 기간은 아직 정하지 않았습니다.","자세히 보기");
dict.en.push("We do not collect your name or contact details. Only the text with phone numbers etc. masked is stored, and sent to AI (OpenAI etc., possibly overseas servers) for classification and translation. A retention period for report text has not been set yet.","Details");
dict.zh.push("不收集姓名和联系方式。仅保存已遮盖电话号码等的内容，并发送给AI（OpenAI等，可能位于境外服务器）用于分类和翻译。投诉内容的保存期限尚未确定。","详情");
dict.ja.push("氏名・連絡先は受け取りません。電話番号などを伏せた文だけを保存し、分類・翻訳のためAI（OpenAIなど、海外サーバーの可能性あり）に送ります。相談内容の保存期間は未定です。","詳細");
dict.ko.push("앱 안에서는 알림을 받을 수 없어요. '다른 브라우저로 열기'로 연 뒤 알림을 켜세요.", "다른 브라우저로 열기");
dict.en.push("You can't get notifications inside an app. Use 'Open in another browser', then turn on notifications.", "Open in another browser");
dict.zh.push("在应用内无法接收通知。请用“在其他浏览器中打开”后再开启通知。", "在其他浏览器中打开");
dict.ja.push("アプリ内では通知を受け取れません。「他のブラウザで開く」で開いてから通知をオンにしてください。", "他のブラウザで開く");
dict.ko.push("이 폰에 내 민원이 저장돼요. QR을 다시 찍거나 이 주소로 오면 바로 볼 수 있어요", "다른 폰에서 보려면 주소를 복사해 두세요", "이 폰에서 넣은 민원", "건", "회신 확인하기", "회신이 오면 이 화면에 보여 드려요");
dict.en.push("Your report is saved on this phone. Scan the QR again or open this link to see it right away", "To view it on another phone, copy the link now", "Reports from this phone", "", "Check replies", "When a reply arrives it will show on this screen");
dict.zh.push("您的投诉已保存在这部手机上。再次扫描二维码或打开此链接即可直接查看", "如需在其他手机上查看，请先复制链接", "这部手机提交的投诉", "件", "确认回复", "收到回复后会显示在此页面");
dict.ja.push("この端末に内容が保存されます。QRを再度読み取るかこのリンクを開くとすぐ確認できます", "別のスマホで見るにはリンクをコピーしておいてください", "このスマホで送った相談", "件", "返信を確認", "返信が届くとこの画面に表示されます");
dict.ko.push("회신 받을 이메일 (선택)", "적어 두면 처리 현황과 회신을 메일로 보내 드려요.", "이 화면을 닫아도 받을 수 있어요.", "회신을 보내는 데 이메일을 쓰는 것에 동의해요", "받는 것: 이메일 · 쓰는 곳: 처리 현황과 회신 보내기", "지우는 때: 최종 회신 7일 뒤(회신이 없어도 접수 30일 뒤)", "동의하지 않아도 민원은 접수돼요.", "이메일 주소를 다시 확인해 주세요", "이메일로 회신을 받으려면 동의에 체크해 주세요", "처리 현황을 메일로 보내 드려요", "적어 주신 이메일로 접수 확인 메일이 가요.", "진행 안내와 회신도 같은 주소로 보내 드려요.", "메일이 안 보이면 스팸함을 확인해 주세요.", "이름·전화번호는 받지 않아요. 이메일은 적은 분만 받아 회신을 보내는 데만 쓰고, 최종 회신 7일 뒤 지웁니다. 전화번호 등을 가린 글만 저장하고, 접수·회신을 위해 AI(분류·번역에 OpenAI 등, 해외 서버일 수 있음)에 보냅니다. 이메일은 AI에 보내지 않습니다. 민원 글 보관 기간은 아직 정하지 않았습니다.");
dict.en.push("Email for replies (optional)", "If you add it, we will email you progress updates and the reply.", "You get them even after closing this screen.", "I agree to the use of my email for sending replies", "We collect: email · Used for: sending progress updates and replies", "Deleted: 7 days after the final reply (or 30 days after the report if there is no reply)", "Your report is accepted even if you do not agree.", "Please check your email address", "To get replies by email, please tick the consent box", "We will email you progress updates", "A confirmation email is on its way to the address you gave.", "Progress updates and the reply will go to the same address.", "If you do not see it, check your spam folder.", "We do not collect your name or phone number. Email is collected only if you enter it, used only to send replies, and deleted 7 days after the final reply. Only the text with phone numbers etc. masked is stored, and sent to AI (OpenAI etc., possibly overseas servers) for classification and translation. Email is not sent to AI. A retention period for report text has not been set yet.");
dict.zh.push("接收回复的邮箱（选填）", "填写后，我们会通过邮件发送处理进度和回复。", "即使关闭此页面也能收到。", "我同意将邮箱用于发送回复", "收集内容：邮箱 · 用途：发送处理进度和回复", "删除时间：最终回复7天后（如无回复，则受理30天后）", "不同意也可以提交投诉。", "请重新确认邮箱地址", "如需通过邮件接收回复，请勾选同意", "我们会通过邮件发送处理进度", "受理确认邮件将发送到您填写的邮箱。", "进度通知和回复也会发送到同一地址。", "如果没有看到邮件，请检查垃圾邮件箱。", "不收集姓名和电话号码。邮箱仅在您填写时收集，只用于发送回复，并在最终回复7天后删除。仅保存已遮盖电话号码等的内容，并发送给AI（OpenAI等，可能位于境外服务器）用于分类和翻译。邮箱不会发送给AI。投诉内容的保存期限尚未确定。");
dict.ja.push("返信を受け取るメールアドレス（任意）", "入力すると、対応状況と返信をメールでお送りします。", "この画面を閉じても受け取れます。", "返信の送信にメールアドレスを使うことに同意します", "受け取るもの：メールアドレス · 使い道：対応状況と返信の送信", "削除時期：最終返信の7日後（返信がなくても受付から30日後）", "同意しなくても相談は受け付けます。", "メールアドレスをもう一度確認してください", "メールで返信を受け取るには、同意にチェックしてください", "対応状況をメールでお送りします", "入力いただいたメールアドレスに受付確認メールが届きます。", "進捗のお知らせと返信も同じアドレスにお送りします。", "メールが見当たらない場合は迷惑メールフォルダをご確認ください。", "氏名・電話番号は受け取りません。メールアドレスは入力した方からのみ受け取り、返信の送信にだけ使い、最終返信の7日後に削除します。電話番号などを伏せた文だけを保存し、分類・翻訳のためAI（OpenAIなど、海外サーバーの可能性あり）に送ります。メールアドレスはAIに送りません。相談内容の保存期間は未定です。");
dict.ko.push("지자체 이관 뒤에도 상생지원단 회신이 오면 이 화면에 보여요.");
dict.en.push("Even after the handover to the local government, a reply from the Coexistence Support Team will appear on this screen.");
dict.zh.push("即使已移交地方政府，共生支援团的回复也会显示在此页面。");
dict.ja.push("自治体への引き継ぎ後も、共生支援団の返信が届いたらこの画面に表示されます。");
dict.ko.push("회신은 메일과 내 민원 화면으로 받아요", "회신은 내 민원 화면으로 받아요");
dict.en.push("Replies come by email and on your report screen", "Replies come on your report screen");
dict.zh.push("回复会发到邮箱和“我的投诉”页面", "回复会显示在“我的投诉”页面");
dict.ja.push("返信はメールと「相談の状況」画面に届きます", "返信は「相談の状況」画面に届きます");
dict.ko.push("지금은 이 구역에서 민원을 받지 않습니다", "처음 화면으로");
dict.en.push("This area is not accepting reports right now", "Back to the start page");
dict.zh.push("目前此区域暂不受理投诉", "返回首页");
dict.ja.push("現在このエリアでは相談を受け付けていません", "最初の画面へ");
dict.ko.push("이 기기에서 지우기");
dict.en.push("Clear from this device");
dict.zh.push("从此设备清除");
dict.ja.push("この端末から削除");
// 시민 화면의 오류·대기 안내(ui/index.tsx, public.tsx, providers.tsx). 이 사전은 외국어를 고른 사람만 늦게 받는다.
dict.ko.push("이 화면을 볼 권한이 없습니다", "이미 처리된 민원입니다", "잠시 뒤에 다시 보내 주세요(", "분 뒤", ")", "인터넷 연결을 확인해 주세요", "서버에 잠시 문제가 있어요. 잠시 뒤 다시 시도해 주세요", "요청을 처리하지 못했어요. 잠시 뒤 다시 시도해 주세요", "다시 시도", "문의 번호", "불러오는 중…", "가상 민원", "시간 이동");
dict.en.push("You do not have permission to view this screen", "This report has already been handled", "Please try again shortly (", " min later", ")", "Please check your internet connection", "The server has a temporary problem. Please try again shortly.", "We could not process the request. Please try again shortly.", "Try again", "Reference number", "Loading…", "Demo report", "Time shift");
dict.zh.push("您没有查看此页面的权限", "该投诉已处理", "请稍后再试（", "分钟后", "）", "请检查网络连接", "服务器暂时出现问题，请稍后重试。", "未能处理请求，请稍后重试。", "重试", "咨询编号", "加载中…", "模拟投诉", "时间偏移");
dict.ja.push("この画面を見る権限がありません", "この相談はすでに処理されています", "しばらくしてから再送してください（", "分後", "）", "インターネット接続を確認してください", "サーバーに一時的な問題があります。しばらくしてからもう一度お試しください。", "リクエストを処理できませんでした。しばらくしてからもう一度お試しください。", "再試行", "お問い合わせ番号", "読み込み中…", "デモ相談", "時間移動");
dict.ko.push("회신이 온 뒤에 남길 수 있어요");
dict.en.push("You can leave feedback after a reply arrives");
dict.zh.push("收到回复后才能留下评价");
dict.ja.push("返信が届いてから評価を残せます");
dict.ko.push("처음 화면");
dict.en.push("Home");
dict.zh.push("首页");
dict.ja.push("ホーム");
dict.ko.push("필수 항목입니다", "조금 더 길게 써 주세요", "입력한 값을 확인해 주세요", "전화번호가 들어 있습니다", "주소가 들어 있습니다", "금액이 들어 있습니다", "보상 약속이 들어 있습니다", "링크가 들어 있습니다", "개인정보가 들어 있습니다");
dict.en.push("This field is required", "Please write a little more", "Please check the value you entered", "It contains a phone number", "It contains an address", "It contains an amount of money", "It contains a promise of compensation", "It contains a link", "It contains personal information");
dict.zh.push("此项为必填", "请再多写一些", "请检查输入的内容", "包含电话号码", "包含地址", "包含金额", "包含补偿承诺", "包含链接", "包含个人信息");
dict.ja.push("必須項目です", "もう少し詳しく入力してください", "入力内容を確認してください", "電話番号が含まれています", "住所が含まれています", "金額が含まれています", "補償の約束が含まれています", "リンクが含まれています", "個人情報が含まれています");
export function translate(locale: string) {
  const messages = Object.fromEntries(dict[locale].map((v, i) => ["m" + i, v]));
  const t = createTranslator({ locale, messages });
  return Object.fromEntries(dict.ko.map((key, i) => [key, t("m" + i)]));
}
