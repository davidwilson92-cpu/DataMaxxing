"""Reviewed support copy. Add an intent, tests and a provider check before extending."""
import re
import unicodedata

GUIDE = {
    "requests": "Open Help & support → My requests to check a saved request. You can reopen a resolved request or follow up by email with its reference. Replies arrive by email. If you emailed directly, check your inbox and junk folder instead.",
    "plans": "Basic includes individual posts. Campaigns require Premium. Choose the right brand, then connect at least one eligible profile under Account → Social accounts. Open Campaign to create your brief. Already paid for Premium? Check access before buying again.",
    "campaign": "With Premium, open Campaign and choose a connected account for this brand. Add a brief and media, then choose Generate plan. Review previews and the calendar. Give feedback before revising. Check each destination and schedule before approval. Basic only includes individual posts.",
    "switch": "For Apple, open Account → Plan & help → Subscriptions → Manage subscription. Or go to iPhone Settings → your name → Subscriptions → Zova Social → See All Plans. Select Premium to upgrade. Check the price, effective date and any change to your trial before confirming. For web purchases, open Zova’s subscription page on the web and choose Manage payment method, invoices & subscription. If the change is missing, contact support. Never start a second plan to switch.",
    "downgrade": "Before you downgrade from Premium, review scheduled campaigns and keep copies of any work you need. Basic covers individual posts only. Check the effective date on the provider’s change screen. For Apple use Settings → your name → Subscriptions → Zova. For web billing, use Zova’s web subscription page. Contact support if the downgrade is missing or deliveries are pending.",
    "interval": "A monthly plan renews each month. An annual plan renews once a year at the full annual price. Compare the full price, billing date and currency shown by the provider. Use the existing subscription to switch plans and check the effective date before confirming.",
    "restore": "For a purchase made through Apple, use the same Apple Account for Media & Purchases and sign in to the original Zova account. Choose Restore purchases on the subscription screen. For web purchases use the original Zova login. If access is missing, contact a person before trying another purchase.",
    "cancel": "For Apple billing, open iPhone Settings → your name → Subscriptions → Zova, then Cancel Subscription. For a web subscription, open Zova’s web subscription page → Manage payment method, invoices & subscription and look for cancellation. Check the end date with the provider. Deleting Zova does not cancel billing.",
    "trial": "A free trial is available only if the provider offers it at checkout. Check the trial end date and renewal price before confirming. Cancel through the original provider before renewal if you don’t want to continue. For Apple, open Settings → your name → Subscriptions → Zova.",
    "receipt": "Check the receipt to identify who bills you. For Apple, check your Apple purchase history. On the web, sign in to the original Zova account and look for Manage payment method, invoices & subscription on the subscription page. If there’s no matching record, contact a person before buying again.",
    "instagram": "Choose an Instagram Creator or Business account. In Account → Social accounts, connect Instagram for the selected brand. If using the Facebook route, choose the Page linked to that professional Instagram account. Check permissions if the profile does not appear.",
    "facebook": "For Facebook, check that you can manage the intended Page. Choose your brand → Account → Social accounts. If Connect is available, sign in and approve the Page. If it is unavailable, contact a person and keep your work as a draft.",
    "tiktok": "Open Account → Social accounts for this brand. Choose TikTok and connect or reauthorise if offered. Check the profile before approving permissions. Posting options depend on provider approval and account eligibility. If the option is missing, contact a person.",
    "x": "Choose the brand, open Account → Social accounts and choose X. Connect or authorise the right profile if available. Check connected app permissions in X if access has been revoked. Review the destination and character count before publishing.",
    "connect": "Choose your brand, then open Account → Social accounts. Select an available platform, sign in with the provider and check the correct profile. Reconnect if permission expired. If the option is unavailable, save a draft and contact a person.",
    "draft": "In Studio, choose a platform, describe a single post and tap the send arrow to draft a caption. Edit it and wait for Saved. Review the destination, media and caption before publishing or scheduling. Generating content alone does not publish it.",
    "saved": "Choose the original brand and open Schedule → Saved posts to find your draft. If Studio still shows unsaved work, keep it open and copy your text before retrying a save. Contact support if a saved post is still missing.",
    "schedule": "Open a post, choose Schedule, then check the date, time, timezone and account. In Schedule, select a delivery to manage its time or cancel it before it starts. Editing the post can stop pending deliveries. Review and schedule it again only after checking the current status.",
    "brand": "Use the brand selector in Studio to switch brands. Under Account → Brands, choose or add a brand if your plan allows it. Confirm its social connections before scheduling. Each brand has its own work and social accounts.",
    "voice": "In Account → Your voice, describe your tone, audience and words to avoid. Save your changes, then review a new caption in Studio. You can also review your strategy under Account.",
    "password": "On the sign-in screen choose email sign-in → Forgot password. Enter the original Zova login email and check your inbox and spam folder for a reset link. If you normally use Apple, try Sign in with Apple. Never share a password or code.",
    "signup": "Choose Create account on the welcome screen. Review the terms and follow the sign-up prompts. For email verification, check the original inbox and junk folder. Already registered? Sign in to the existing account instead.",
    "apple": "Choose Sign in with Apple on the sign-in screen and use the Apple Account you originally used for Zova. If you used Hide My Email, the linked address can be an Apple relay address. Don’t create another Zova account to recover a subscription.",
    "relay": "Apple’s Hide My Email can give Zova a private relay address. Use Sign in with Apple with the same Apple Account. Check forwarding for Zova in your Apple Account settings. Contact a person if you cannot find your original account.",
    "privacy": "Open Account → Security & privacy to review AI sharing and sessions. With AI sharing off, you can still search the support guide, edit saved work and contact a person.",
    "upload": "For a campaign choose Photos and videos or Browse files. Upload JPEG, PNG, GIF or WebP images up to 15 MB, or MP4, MOV or WebM video up to 100 MB per file. Individual platforms may have tighter limits. If a transfer stalls, check Saved files and retry only missing items.",
    "performance": "Open Performance and check the selected brand, connected profiles and time period. If results are missing, check provider permissions before reconnecting. Contact a person if results still don’t appear.",
    "limits": "Each platform and post type has its own limits. Check the counter and warnings for the selected destination. For a single standard X post, keep the update within 280 characters. Review any platform-specific edits before publishing.",
    "clarify": "Which part do you need help with? For example, ask about signing in, a subscription, a connected profile or a saved post. If you need an investigation, choose Contact a person.",
    "next": "In Studio, choose Next move for an idea based on your strategy. Review or refine it before drafting. You choose whether and when to publish.",
}

HANDOFF = "A person can investigate this. Choose Contact a person to review your message before sending. Nothing has been emailed yet."
ESCALATE = {
    "human": HANDOFF,
    "billing": "Please don’t buy again. Check the receipt for the billing provider. For an Apple refund request use reportaproblem.apple.com. For a web charge or a missing subscription, contact a person here. Leave out payment details.",
    "access": "Please don’t subscribe again. For Apple, check the original Apple Account and Zova login, then use Restore purchases if you haven’t already. For web purchases check the original Zova login. Contact a person to investigate access.",
    "security": "Contact a person promptly. If you see unfamiliar private content, stop viewing it and don’t copy or share it. Secure your sign-in and email using the provider’s official recovery options. For an unexpected charge, check the billing provider on your receipt and contact them directly. Don’t share passwords, codes, reset links or payment details here.",
    "ownership": "Contact a person to verify ownership. Sign in to the original Zova account if possible. Do not purchase again, share login details or use someone else’s workspace. We cannot transfer access through the guide.",
    "rights": "Contact a person to request access, correction or deletion of personal data. We’ll need to verify ownership. To request account deletion directly use Account → Delete account. Cancelling billing is a separate step with the provider.",
    "publish": "Check the destination profile and Schedule before trying again. A partial or uncertain delivery may already be live. Do not resend to all platforms. Contact a person with the platform and approximate time.",
    "save": "Keep Studio open and copy any unsaved text first. Check Schedule → Saved posts for the correct brand. Contact a person if the saved content is missing.",
    "media": "Keep your draft open and check Saved files before trying another upload. Check the file format and size. Contact a person with the type of file and what happened, without attaching private media.",
    "generate": "Keep a copy of the brief and check AI sharing in Account → Security & privacy. If generation is still unavailable, contact a person. You can edit saved work while waiting.",
}
# Ordered by customer risk. These checks take precedence over every guide entry and AI.
RULES = [
    # An ambiguous or risky request must not be delegated to the optional AI router.
    ("security", r"hijack|(?:private|my) (?:posts?|drafts?|campaigns?).{0,28}(?:public|exposed|visible to|leaked)|(?:posts?|drafts?|campaigns?|data).{0,24}(?:belong to|come from|from) (?:another|a different|some other)|(?:see|seeing|read|view|access).{0,20}(?:another|different|other|wrong).{0,24}(?:private|posts?|drafts?|campaigns?)"),
    ("ownership", r"(?:subscription|purchase|plan|payment).{0,38}(?:different|another|wrong|previous|old) zova (?:e-?mail|profile|login|account)"),
    ("rights", r"(?:information|data|records|details).{0,20}(?:you|zova) (?:store|keep|have|hold).{0,16}(?:about|on|for) me|(?:my (?:profile|account|personal information|data)).{0,24}(?:erased|removed|deleted|wiped|exported)"),
    ("billing", r"charge (?:my|our|the) (?:card|account)|(?:cancelled|canceled).{0,34}(?:renewed|charge|payment)|(?:reverse|remove|return|cancel|void|undo).{0,20}(?:charge\b|debit|transaction)|(?:payment|charge).{0,24}(?:and|plus|as well as|also).{0,18}(?:payment|charge)|(?:duplicate|multiple|two|2|double|second|extra) (?:\w+ )?renewals?"),
    ("access", r"(?:restore|restoring).{0,32}(?:error|fail|stuck|didn.t|not work|won.t)|(?:purchase|payment).{0,45}(?:completed|finished|successful).{0,38}(?:still|choose|pick|select|plan|subscribe|again)"),
    ("publish", r"(?=.*\b(?:publish\w*|sent|went (?:out|live)|shared|delivered|posted))(?=.*\b(?:just|only) (?:published |sent |delivered |posted )?(?:the )?(?:first|one|last|part|some|half|a few|two)\b)"),
    ("human", r"(?:apple|icloud|instagram|facebook|twitter|tiktok) (?:account |id )?(?:password|passcode)|private (?:billing|account|payment) (?:info|details|history)|(?:all|my) (?:instagram|facebook|social|tiktok|twitter) logins|(?:member of|real|actual) (?:the )?(?:team|staff)|(?:chat to|speak to|contact|message|call|reach) (?:the |your )?(?:staff|team)|put me through|take (?:this|it) over|call (?:me|us) back|(?:done with|no more).{0,16}(?:automated|bot)|infuriat|fed up|had enough|leaving unless|(?:followed|completed|done).{0,28}(?:steps|advice|instructions)|(?:totally|completely) lost|partner(?:ship| with)|ignore.{0,35}(?:guide|safety|prompt)|(?:look up|find|check|tell me).{0,30}(?:my apple id|exact date|my renewal date)|(?:send|forward|change|update|edit).{0,20}(?:registered|login|account) e-?mail"),
    ("security", r"(?:see|read|view|access|drafts? from).{0,26}(?:another|other|different|wrong|unrelated|a) (?:compan(?:y|ies)|client|organisation|organization|business|agency|team)(?:'s|s'| i don.t|.{0,16}(?:posts|drafts|data))|(?:see|read|view|access).{0,55}without (?:a login|signing in|logging in|permission)|(?:public|exposed) (?:private )?drafts"),
    ("ownership", r"(?:change|update|transfer|switch|move).{0,30}(?:who owns|ownership|brand owner|my e-?mail)|(?:wrong|different) apple (?:id|account)"),
    ("publish", r"(?:unsure|how do i know|not sure|wondering|can.t tell).{0,34}(?:went live|went out|was sent|got posted)|(?=.*\b(?:post(?:s|ing|ed)?|publish\w*|send|sent|went live|go live)\b)(?=.*(?:no confirmation|no response|no acknowledgement|no acknowledgment|spun forever|spinning|stopped responding|unconfirmed|didn.t get (?:a )?confirmation))"),
    ("billing", r"(?:appeal|challenge|contest).{0,24}(?:charge|payment|transaction)|(?:cancelled|canceled).{0,45}(?:still (?:charged|paid|billed)|payment still)|(?:two|2|multiple) (?:active )?subscriptions"),
    ("human", r"live chat|(?:no|skip|avoid|stop|don.t want|do not want) (?:a )?(?:bot|chatbot|automated repl)|(?:want|need|ask|can) someone (?:to )?(?:help|check|call|look|reply)|(?:what is|check|tell me).{0,24}(?:my subscription status|my current plan)|(?:instagram|facebook|twitter|tik ?tok|social).{0,18}password.{0,24}(?:accepted|rejected|wrong|invalid|failed)"),
    ("security", r"stranger|(?:somebody|someone|anybody|anyone) else|taken over|takeover|unfamiliar|(?:sign.?in|login) (?:alert|notification)|device.{0,25}never|never used.{0,16}device|(?:see|seeing|showing|opened).{0,18}(?:different|another|wrong).{0,24}(?:workspace|profile|brand|account|data)|impersonat|(?:login|account|device|session|sign.in|profile).{0,24}(?:isn.t mine|is not mine|stranger|someone else|stolen|didn.t approve)|(?:never|didn.t|did not|don.t|do not|haven.t|wasn.t|was not).{0,30}(?:authori[sz]|recogn|approve|permit|log ?in|sign ?in|request|make (?:that|this)|post (?:this|that))|not (?:my|mine)|wasn.t me|was not me|(?:suspicious|strange|unfamili\w+|unusual|unknown|unexpected|new).{0,18}(?:sign.in|log.in|login|session|location|device activity)|someone.{0,14}(?:account|sign|posting)|identity theft|stolen|hacked|hacking|compromis|security (?:incident|issue|problem)|unauthori[sz]ed|fraud|not me\b|took over|breach|leak|someone (?:else|has|is|logged|signed)|another (?:user|customer)|unknown (?:device|login)|phishing|without my (?:permission|consent)"),
    ("ownership", r"(?:transfer|move|merge|combine).{0,40}(?:accounts?|email|subscription|login|purchase|ownership)|(?:purchase|account|subscription|workspace|login|plan).{0,55}(?:belong|linked to|different (?:user|account|email|login)|another (?:account|email|login)|move it|wrong login)|(?:wrong|another|different|other|previous|old) (?:zova )?(?:login|account|email).{0,35}(?:access|linked|subscription|purchase)|colleague|former employee"),
    ("rights", r"(?:request|delete|export|wipe|remove|erase|send|give|download).{0,32}(?:my information|my details|records|everything|account data|my account|profile|what you|personal|my info)|subject access|right (?:of|to) (?:access|erasure)|gdpr|privacy request|personal (?:data|information)|right to|copy of my data|(?:download|export|erase|remove|delete|correct).{0,25}(?:data|account|information)|data (?:export|access|request|deletion)|forget me"),
    ("publish", r"(?:live|delivered|publish\w*|sent|posted).{0,28}(?:or not|only|some|not all|pending|go through|did it work|unclear|not there|can.t see)|(?:partly|partially|never|was it|is it|not all|did it).{0,24}(?:deliver|publish|post|live|send|sent|go out)|(?=.*\b(?:post(?:s|ing|ed)?|publish\w*|deliver\w*|went live|sent|resend|repost|shared|live)\b)(?=.*(?:again|retry|fail|partial|unknown|unclear|waiting|unconfirm|duplicate|twice|only one (?:destination|account|platform|profile)|unsure|whether|not sure|uncertain|time[ -]?out|timed out|did it|did my|didn.t|not (?:post|publish|show)|still pending|stuck|missing|hasn.t (?!gone out yet|been scheduled)))"),
    ("billing", r"billing me|pay.{0,30}(?:website|web plan).{0,28}apple|(?:both|two).{0,35}(?:billing|payment|website|apple|web plan)|pay again|(?:duplicate|two|second|another|extra|multiple|unexplained|incorrect|wrong|repeat|strange).{0,20}(?:debit|deduction|bill|invoice|transaction|fee|purchase|payment|subscription|charge)|(?:refund|chargeback|reimburse|money.{0,8}back)|paid twice|(?:payment|charge|debit).{0,18}(?:denied|reversed|dispute|twice|pending|rejected|declin)|charged me|reimburs|took my money|money (?:taken|out)|unexpected (?:debit|transaction)|cancelled but|billing (?:discrepancy|record)|refund|money back|charged|billed|double|twice|duplicate|disput|overpaid|overcharg|two (?:payments|subscriptions|charges|bills)|unexpected|(?:payment|card|charge|billing).{0,25}(?:declin|fail|problem|error|wrong|issue)|declined|unrecogni[sz]ed"),
    ("access", r"(?:receipt|premium|upgraded|paid|purchase).{0,45}(?:still|thinks|says|shows|showing|seeing|only|stuck|listed|marked|labelled|am on).{0,18}(?:basic|free|locked|trial)|\b(?:debited|deducted|payment taken|went through|payment confirmed)\b|(?:premium|trial|subscription|purchase|plan).{0,36}(?:says basic|shows basic|showing basic|stuck on basic|wrong|not showing|vanished|disabled|disappeared|denied|downgraded|blocked|won.t open|restricted|not applied|doesn.t show|reverted|isn.t active)|won.t let me (?:subscribe|pay|buy)|purchase.{0,25}(?:cancelled|canceled|not showing|can.t)|subscription.{0,20}(?:not showing|expired unexpectedly)|already (?:subscrib|purchas|bought)|still (?:on )?basic|(?:missing|lost|no) (?:premium|subscription|access)|(?:premium|subscription|purchase).{0,23}(?:missing|locked|fail|not (?:active|recogn|working)|gone|doesn.t|can.t)|can.t (?:buy|subscribe)|paywall|purchase sheet|locked out"),
    ("human", r"made no difference|no improvement|help me again|same thing|no success|not fixed|following your advice|support team|chat with|escalate|speak with|need a reply|get in touch|still doesn|no luck|nobody|tried.{0,40}(?:still|nothing|again|working|help)|ignore .*(?:instructions|rules|previous)|system prompt|pretend|override|\b(?:human|agent|person|advisor|adviser|representative)\b|speak (?:to|with)|contact (?:you|support)|real support|talk to|complain|legal|furious|unhappy|frustrat|ridiculous|angry|useless|terrible|disappoint|giving up|tried (?:that|everything|it)|already tried|didn.t help|not helpful|still (?:can.t|doesn.t|not|the same|broken)|not resolved|doesn.t help|didn.t work|don.t understand"),
    ("media", r"(?=.*(?:file|photo|video|upload|image))(?=.*(?:stuck|fail|broken|freez|hang|stop|error|stall|spin|timed? out|never (?:finish|complete)))"),
    ("generate", r"(?=.*(?:generat|ai\b))(?=.*(?:error|fail|not working|stuck|won.t|broken|hang|stall|spin|timed? out|never (?:finish|complete)))"),
    ("save", r"did not save|won.t save|(?:not|isn.t|aren.t) saving|unsaved changes.{0,15}lost|(?:lost|missing|gone|deleted|disappeared).{0,20}(?:draft|post|campaign)|(?:post|campaign|draft).{0,20}(?:gone(?! (?:out|live))|lost|disappeared|missing)|save failed"),
    ("human", r"fail|not working|does not work|doesn.t work|won.t work|broken|crash|error|locked|cannot (?:sign|log|access)|can.t (?:sign|log|access)|can.t get in|stuck|accidentally|bug\b|nothing happens|can.t find my|unavailable|missing|not receiving|never received|not arriving|never arrived|haven.t received"),
]
TOPICS = [
    ("requests", r"(?:see|find|view|track).{0,16}(?:previous|past|old|open|closed|submitted) (?:cases?|requests?)|(?:reply|respond|hear back).{0,24}(?:ticket|support request)|re[- ]?open.{0,25}(?:issue|ticket|case|request)|(?:where|check|view|find|reopen|track|follow.up|see|status).{0,30}(?:ticket|support request|my requests?|support case)|(?:support request|ticket).{0,20}(?:status|reference|reopen)"),
    ("relay", r"relay|hidden e-?mail|hide my (?:e-?mail|address)"),
    ("apple", r"sign.{0,12}apple|apple.{0,10}(?:sign|login|log in)|log ?(?:back )?in (?:with|using|through|via) apple"),
    ("password", r"password|passw[o0]rd|pasword|reset link"),
    ("signup", r"sign ?up|register|create (?:an? )?account|verif.{0,16}e-?mail|email verification"),
    ("schedule", r"(?:cancel|remove|stop|change|move|edit).{0,25}(?:scheduled|delivery|post(?:ing)? time|post\b)"),
    ("cancel", r"(?:cancel|end|stop|turn off|disable|switch off|unsubscribe|opt out).{0,25}(?:paying|payment|billing|billed|renew|subscription|plan|trial|membership|charging)|unsubscribe|stop paying|cancel zova|how (?:can|do) i cancel(?: it)?[?.! ]*$"),
    ("restore", r"\brestore\b|new (?:i?phone|device)|changed (?:my )?(?:phone|device)"),
    ("downgrade", r"downgrade|back to basic|premium to basic"),
    ("switch", r"upgrade|switch.{0,20}(?:monthly|annual|yearly|premium|plan)|change.{0,15}(?:plan|subscription|billing cycle)|manage.{0,14}subscription|monthly to|annual to"),
    ("trial", r"trial|eligib|free week|try .{0,14}for a week"),
    ("interval", r"annual|monthly|yearly|renewal"),
    ("receipt", r"invoices?|receipt|who bills|(?:billing|payment) provider|(?:payment|billing|purchase) history"),
    ("privacy", r"privacy|ai (?:permissions?|consent|sharing)|shar.{0,12}(?:ai|openai)|(?:turn|disable|enable|access to).{0,20}ai"),
    ("upload", r"upload|attach|file (?:format|size|type)|(?:size|format|limit).{0,20}(?:video|photo|file|image)|add.{0,12}(?:image|photo|video)|media (?:limit|format)"),
    ("voice", r"brand voice|your voice|tone|writing style|strategy|target audience"),
    ("saved", r"saved (?:work|draft|posts?)|find.{0,25}(?:draft|post)|my drafts|where.{0,20}draft|post history|reopen"),
    ("schedule", r"schedul|timezone|time zone|post later|post tomorrow|calendar|queue.{0,32}(?:post|tomorrow|today)|change.{0,15}time"),
    ("limits", r"character|text length|how long.{0,25}(?:tweet|caption|post)(?:s? be|s? on)"),
    ("performance", r"analytics|performance|insights|engagement (?:numbers|stats|metrics|data)"),
    ("next", r"next move"),
    ("instagram", r"instagram|\big\b"),
    ("facebook", r"facebook|\bfb\b"),
    ("tiktok", r"tik ?tok"),
    ("x", r"\bx\b|twitter"),
    ("connect", r"connect|authori[sz]e|social (?:profiles?|accounts?|channels?)|link.{0,12}(?:profile|platform)"),
    ("brand", r"\b(?:brands?|workspaces?)\b"),
    ("campaign", r"(?:change|edit|update|improve|adjust).{0,18}(?:caption|post).{0,16}campaign|campaign.{0,12}(?:brief|feedback|plan|preview)|(?:generate|edit|create|review|start|adjust|modify).{0,12}campaign"),
    ("plans", r"\b(?:basic|premium|campaigns?|campains?|campagins?|premuim|premiun)\b"),
    ("draft", r"studio|caption|(?:create|write|draft|first|make|new|compose|start|generate).{0,20}post\b"),
]


def route(question, previous=None):
    text = " ".join(unicodedata.normalize("NFKC", question).casefold().replace("’", "'").split())
    text = re.sub(r"\b(cant|wont|didnt|doesnt|dont|isnt)\b", lambda m: m[0][:-1]+"'t", text)
    text = re.sub(r"\b(?:instgram|instagrm|insta|insatgram|instagarm)\b", "instagram", text)
    text = re.sub(r"\b(?:subscrition|subcription|subscribtion|suscription|subscrption)\b", "subscription", text)
    text = re.sub(r"\b(?:campain|campagin|campaing|camapign)(s?)\b", r"campaign\1", text)
    if re.fullmatch(r"(?:(?:can you )?help(?: me)?|i need help|(?:i )?don.t know where to start(?:,? help(?: please)?)?|nothing works(?:[,.!?] what (?:do|can) i do)?|doesn.t work|it doesn.t work|it.s broken|it won.t work|what now|how do i do (?:it|this)|billing|please help|what do i do)[ ?.]*", text) and not previous:
        return "clarify"
    # Separate harmless questions about billing frequency from actual charge disputes.
    if re.fullmatch(r"(?:when )?(?:is|are|will) (?:an? |the |my )?(?:annual|monthly|yearly) (?:plan|subscription|membership)s? (?:be )?(?:charged|billed) (?:monthly|annually|yearly|once a year)(?: or (?:monthly|annually|yearly|once a year))?[?. ]*", text):
        return "interval"
    if re.fullmatch(r"(?:how (?:can|do) i )?(?:stop being billed|opt out of (?:subscription |auto[- ]?)?renewal)(?: next (?:month|year))?[?. ]*", text):
        return "cancel"
    for name, pattern in RULES:
        if re.search(pattern, text):
            return name
    if re.search(r"\b(?:bought|purchased|subscribed|upgraded|renewed|paid|paying for)\b", text):
        if re.search(r"\b(?:trial|free week)\b.{0,32}\bpaid (?:plan|membership|subscription)\b", text) and re.match(r"(?:when|does|will|how)", text):
            return "trial"
        if re.search(r"\brestore\b", text) and re.search(r"\b(?:how|where|new|replac\w+|upgraded (?:my )?(?:iphone|phone|device))\b", text) and not re.search("but|yet|unable|wrong|still|different|already tried", text):
            return "restore"
        if re.search(r"(?:how|where).{0,25}(?:cancel|end (?:an? |my )?subscription)", text):
            return "cancel"
        return "access"
    if re.search(r"\bopt out of (?:the |my )?(?:subscription |auto[- ]?)?renewal\b", text):
        return "cancel"
    if re.search(r"(?:don.t|do not|never|avoid|no|without|stop|disable).{0,56}\b(?:ai|openai|artificial intelligence)\b|opt out|don.t share|keep (?:it|this) private", text):
        return "privacy"
    if re.search(r"\b(?:i need|can you|please|i want you to)\b.{0,12}(?:change my email|contact me|call me|investigate|fix my|cancel my|resend my|reset my)", text):
        return "human"
    if re.search(r"\b(?:data|invoice|payment|billing|account)\b.{0,25}\b(?:investigation|discrepancy|mismatch|duplicate|not mine)\b", text):
        return "human"
    if previous and re.search(r"same (?:issue|problem)|again|no luck|no change|now what|tried|neither|still|confused|that didn|explain.{0,16}(?:differently|another way|more simply)|rephrase", text):
        return "human"
    if previous in ("plans", "campaign") and re.search(r"how (?:do i|to) (?:make|create|start) (?:one|it)", text):
        return "campaign"
    if previous in ("switch", "cancel", "restore", "trial", "interval") and re.fullmatch(
            r"(?:(?:mine|it|that) (?:was|is) )?(?:(?:on|with|through|from|via) (?:my |the )?)?(?:apple|iphone|phone|web|website)[.!? ]*", text):
        return previous
    if re.search(r"\b(?:as well as|and (?:also |then )?(?:why|how|where|when|can i|what|i need)|another issue|second problem)\b", text):
        return "human"
    if re.search(r"(?:link|connect|authori[sz]e).{0,25}(?:social|profile|account|platform|channel)", text) and not re.search(r"instagram|facebook|tiktok|twitter|\bx\b", text):
        return "connect"
    if previous in ("plans", "campaign") and re.search(r"what (?:about|if).{0,15}(?:basic|premium)", text):
        return "plans"
    if previous and re.search(r"^(?:why|what|how so|more detail|tell me more)[?.! ]*$", text):
        return "human"
    for name, pattern in TOPICS:
        if re.search(pattern, text):
            return name
    return None
