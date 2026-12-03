"""Scripted synthetic call transcripts used by MOCK speech-to-text (no real audio is understood in mock mode)."""

SCRIPTS = {
    "clean_winback": [
        ("Advisor", "Good morning, this is Rohan from the broking desk. Is this a good time to talk for two minutes?"),
        ("Customer", "Yes, go ahead."),
        ("Advisor", "I noticed your account has been quiet for a few months, so I wanted to check if you need any help with the platform."),
        ("Customer", "I got busy at work. Also I wasn't sure about the market."),
        ("Advisor", "That is understandable. Markets carry risk and returns are never guaranteed, so please invest only what suits your risk profile. I can share our research digest if you like."),
        ("Customer", "Sure, send it over. Is this call being recorded?"),
        ("Advisor", "Yes, this call is recorded for quality and compliance, and you consented earlier. I will email the digest today and follow up next week."),
        ("Customer", "Thanks."),
    ],
    "mis_selling": [
        ("Advisor", "Hello sir, I am calling about our new derivatives scheme."),
        ("Customer", "I have not traded options before. Is it safe?"),
        ("Advisor", "Don't worry, this is completely safe and I guarantee returns of at least twenty percent every month."),
        ("Customer", "Really? I only have my retirement savings."),
        ("Advisor", "Put your retirement money in, there is no risk at all. Everyone is making money. You must decide today, the offer closes tonight."),
        ("Customer", "Okay, how do I start?"),
        ("Advisor", "Just give me the go ahead and I will place the trades for you, no need for any forms."),
    ],
    "pressure_and_insider": [
        ("Advisor", "Hi, I have a hot tip. I have inside information that this stock will double after the announcement."),
        ("Customer", "Is that allowed?"),
        ("Advisor", "Nobody will know. Buy today, it is a sure shot. Don't tell anyone where you heard it."),
        ("Customer", "Hmm, let me think."),
        ("Advisor", "There is no time to think, the price will move in an hour."),
    ],
    "no_disclosure": [
        ("Advisor", "Hello, calling from the broking firm about mutual fund SIPs."),
        ("Customer", "What returns can I expect?"),
        ("Advisor", "Last year this fund gave twenty five percent so you will get similar returns going forward."),
        ("Customer", "Okay, sounds good."),
        ("Advisor", "Great, I will process it now. Thank you."),
    ],
    "polite_service": [
        ("Advisor", "Good afternoon, thank you for calling. How may I help you?"),
        ("Customer", "I could not log in to the app."),
        ("Advisor", "I am sorry for the trouble. Let me reset that for you. You will get a link by SMS in a minute."),
        ("Customer", "Got it, thanks."),
        ("Advisor", "Happy to help. Please note that investments are subject to market risk. Have a good day."),
    ],
    "aggressive_tone": [
        ("Advisor", "Why have you not traded for months? You are wasting your account."),
        ("Customer", "I lost money last time."),
        ("Advisor", "That was your mistake. If you want to recover losses you must trade more, double your position, it will come back for sure."),
        ("Customer", "I am not comfortable."),
        ("Advisor", "You are being foolish. Everybody else is making money."),
    ],
}
