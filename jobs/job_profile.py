"""
job_profile.py - who the Job Scout hunts for. This is the "ICP file" from the guide:
if you can't write down what a good job looks like, the scout brings back noise.

Edit the lists below to change what it finds. Everything is matched in lowercase.
"""

# ---- What you want: role keywords, grouped. Title matches count most. ----
ROLE_GROUPS = {
    "AI training": [
        "ai trainer", "ai training", "ai tutor", "rlhf", "llm", "ai evaluator", "model evaluat",
        "evaluator", "rater", "red team", "red-team", "prompt", "ai writer", "ai content",
        "search quality", "response evaluat", "generalist expert", "ai reviewer", "ai specialist",
    ],
    "Annotation": [
        "annotat", "data label", "labeling", "labelling", "labeler", "data tagger", "tagging",
        "transcri", "data collection", "content moderat", "data entry",
    ],
    "Generalist": [
        "virtual assistant", "research assistant", "researcher", "content writer", "copywriter",
        "writer", "editor", "proofread", "customer support", "customer service", "support specialist",
        "operations assistant", "admin assistant", "administrative", "community", "fact check",
    ],
}

# ---- Never show these: wrong level or wrong skills ----
EXCLUDE_TITLE = [
    "senior", "sr.", "staff ", "principal", "lead ", "head of", "director", "manager", "vp ",
    "engineer", "developer", "devops", "architect", "data scientist", "machine learning engineer",
    "software", "full stack", "full-stack", "frontend", "front-end", "backend", "back-end",
    "account executive", "sales", "intern ", "physician", "nurse", "attorney", "lawyer",
]
# exception: these are fine even though they contain an excluded word
ALLOW_DESPITE = ["prompt engineer"]

# ---- Language: English only. A job whose title names another language is dropped ----
OTHER_LANGUAGES = [
    "german", "french", "spanish", "portuguese", "italian", "dutch", "japanese", "korean",
    "chinese", "mandarin", "cantonese", "arabic", "hindi", "turkish", "polish", "russian",
    "swedish", "norwegian", "danish", "finnish", "vietnamese", "thai", "indonesian", "hebrew",
    "greek", "czech", "romanian", "hungarian", "ukrainian", "bengali", "tagalog", "malay",
]

# ---- Location: remote worldwide. Regions you can work from count as a match ----
WORLDWIDE_WORDS = ["worldwide", "anywhere", "global", "international", "remote (any", "all countries"]
OPEN_TO_YOU = ["nigeria", "africa", "emea", "lagos"]   # "south africa" alone does not count
# phrases that mean "only people in this place" (dropped unless it also says worldwide/Africa)
RESTRICTED_WORDS = [
    "usa only", "us only", "u.s. only", "united states only", "us-based", "us based",
    "must be located in the us", "must reside in the us", "uk only", "eu only", "europe only",
    "canada only", "australia only", "north america only", "latam only", "india only",
    "us-remote", "us remote", "(us)", "[us]", "us citizens", "uk-based", "uk based",
    "native australian", "native american english", "native british", "native canadian",
    "native us ", "native uk ",
]

# Words in the description alone only count for these AI-data roles (a job that just
# mentions "writer" or "llm" somewhere in its text is usually something else)
DESCRIPTION_OK = ["ai trainer", "ai training", "rlhf", "annotat", "data label", "labeling",
                  "labelling", "ai evaluator", "model evaluat", "rater", "ai tutor"]

# ---- Good signs for your level ----
LEVEL_WORDS = ["entry level", "entry-level", "junior", "no experience", "part-time", "part time",
               "freelance", "contract", "flexible hours", "work from home"]

MAX_AGE_DAYS = 30        # ignore jobs older than this
SHOW_MIN_SCORE = 3       # the website shows jobs scoring 3/8 or more
STRONG_SCORE = 6         # "strong match" badge
