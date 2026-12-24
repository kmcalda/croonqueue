from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import logging
import os
import re
import time
import wave
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

import httpx

try:
    import aiohttp
    import edge_tts
    from edge_tts.communicate import check_response
    from edge_tts.constants import SEC_MS_GEC_VERSION, WSS_HEADERS, WSS_URL
    from edge_tts.drm import DRM
    from edge_tts.exceptions import (
        ConnectionClosedBeforeAudio,
        NoAudioReceived,
        UnexpectedResponse,
        UnknownResponse,
        WebSocketError,
    )
    from edge_tts.network import SSL_CTX, ws_receive_timeout
    from edge_tts.protocol import (
        connect_id,
        date_to_string,
        get_headers_and_data,
        mkssml,
        ssml_headers_plus_data,
    )

    _EDGE_TTS_IMPORTS_OK = True
except ImportError:  # pragma: no cover - optional at import time
    aiohttp = None
    edge_tts = None
    _EDGE_TTS_IMPORTS_OK = False

from .models import (
    AiDjCapabilities,
    AiDjProviderCapability,
    DjAnnouncement,
)

logger = logging.getLogger("croonqueue.ai_dj")

DEFAULT_GEMINI_MODEL = "gemini-3.8-flash-tts"
DEFAULT_GEMINI_VOICE = "Kore"
DEFAULT_CLOUDFLARE_MODEL = "@cf/deepgram/aura-2-en"
DEFAULT_FISH_MODEL = "s3-pro-free"
# Public Fish Voice Library voices selected for CroonQueue's Taglish DJ.
DEFAULT_FISH_VOICE_IDS = {
    "female": "f46cadeb479e4a8bbd0a883ba8b61782",  # Lively Filipino
    "male": "5e28d508502b4231aacbdb03f9c9291f",  # Jogie
}
DEFAULT_PROVIDER = "fish"
DEFAULT_LANGUAGE = "taglish"
FISH_API_URL = "https://api.fish.audio/v1/tts"
FISH_MAX_ATTEMPTS = 2
FISH_RETRY_DELAY_SECONDS = 0.25
FISH_RATE_LIMIT_COOLDOWN_SECONDS = 60.0
DEFAULT_SAMPLE_RATE = 24000
DEFAULT_CHANNELS = 1
MAX_CLIPS = 128
MAX_PREWARM_ATTEMPTS = 256
SYNTH_TIMEOUT_SECONDS = 12.0
PREWARM_WINDOW_MS = 60_000
DJ_PHASES = {"INTRO", "NEXT", "SCORE"}

PROVIDERS = ("gemini", "cloudflare", "edge", "fish")
DEVICE_PROVIDER = "device"
ALL_PROVIDERS = (DEVICE_PROVIDER, *PROVIDERS)
PROVIDER_LABELS = {
    "device": "Device Voice (Offline)",
    "gemini": "Gemini TTS",
    "cloudflare": "Cloudflare Aura-2",
    "edge": "Edge TTS (Neural)",
    "fish": "Fish Audio S3 Pro (Free)",
}
PROVIDER_LANGUAGES = {
    "device": ("taglish", "english"),
    "gemini": ("taglish", "english"),
    "cloudflare": ("english",),
    "edge": ("taglish", "english"),
    "fish": ("taglish", "english"),
}
PROVIDER_GENDERS = {
    "device": ("female",),
    "gemini": ("female", "male"),
    "cloudflare": ("female", "male"),
    "edge": ("female", "male"),
    "fish": ("female", "male"),
}
LANGUAGES = ("taglish", "english")
STYLES = ("sarcastic", "hype", "chill", "roast")
STYLE_OPTIONS = ("random", *STYLES)
GENDERS = ("female", "male")
PHASE_MODES = ("both", "countdown", "score")
COUNTDOWN_PHASES = frozenset({"INTRO", "NEXT"})

GEMINI_VOICES = {
    "female": {
        "sarcastic": "Kore",
        "hype": "Laomedeia",
        "chill": "Sulafat",
        "roast": "Aoede",
    },
    "male": {
        "sarcastic": "Orus",
        "hype": "Puck",
        "chill": "Schedar",
        "roast": "Fenrir",
    },
}

CLOUDFLARE_SPEAKERS = {
    "female": {
        "sarcastic": "asteria",
        "hype": "aurora",
        "chill": "athena",
        "roast": "andromeda",
    },
    "male": {
        "sarcastic": "apollo",
        "hype": "atlas",
        "chill": "arcas",
        "roast": "orion",
    },
}

EDGE_VOICES = {
    "taglish": {
        "female": "fil-PH-BlessicaNeural",
        "male": "fil-PH-AngeloNeural",
    },
    "english": {
        "female": "en-US-AvaMultilingualNeural",
        "male": "en-US-AndrewMultilingualNeural",
    },
}

EDGE_STYLE_PARAMS = {
    "sarcastic": ("-2%", "-8Hz"),
    "hype": ("+16%", "-8Hz"),
    "chill": ("-10%", "-8Hz"),
    "roast": ("+6%", "-8Hz"),
}

FISH_STYLE_SPEEDS = {
    "sarcastic": 1.0,
    "hype": 1.12,
    "chill": 0.92,
    "roast": 1.02,
}

FISH_PHASE_DIRECTIONS = {
    "countdown": {
        "sarcastic": "[sarcastic, playful, teasing]",
        "hype": "[excited, energetic]",
        "chill": "[calm, relaxed, friendly]",
        "roast": "[sarcastic, confident, mocking]",
    },
    "score": {
        "sarcastic": "[sarcastic, smug, amused]",
        "hype": "[excited, thrilled, celebratory]",
        "chill": "[calm, warm, satisfied]",
        "roast": "[sarcastic, mocking, amused]",
    },
}

FISH_EMPHASIS_RE = re.compile(
    r"(?<!<emphasis>)\b(talaga|grabe|solid|bongga)\b(?!</emphasis>)",
    re.IGNORECASE,
)

FISH_PRONUNCIATION_ITEMS = (
    {
        "key": "ang galing",
        "value": "ang GA-ling",
        "type": "alias",
        "case_sensitive": False,
    },
    {
        "key": "at galing",
        "value": "at GA-ling",
        "type": "alias",
        "case_sensitive": False,
    },
    {
        "key": "galing mo",
        "value": "GA-ling mo",
        "type": "alias",
        "case_sensitive": False,
    },
    {
        "key": "galing talaga",
        "value": "GA-ling talaga",
        "type": "alias",
        "case_sensitive": False,
    },
    {
        "key": "galing!",
        "value": "GA-ling!",
        "type": "alias",
        "case_sensitive": False,
    },
    {
        "key": "galing.",
        "value": "GA-ling.",
        "type": "alias",
        "case_sensitive": False,
    },
    {
        "key": "galing,",
        "value": "GA-ling,",
        "type": "alias",
        "case_sensitive": False,
    },
    {
        "key": "galing?",
        "value": "GA-ling?",
        "type": "alias",
        "case_sensitive": False,
    },
)

EDGE_TTS_OUTPUT_FORMAT = "audio-24khz-96kbitrate-mono-mp3"
EDGE_TTS_MAX_ATTEMPTS = 2
EDGE_TTS_RETRY_DELAY_SECONDS = 0.25
EDGE_RATE_LIMIT_COOLDOWN_SECONDS = 60.0
_EDGE_TTS_MODULE = edge_tts

PERSONA_STYLES = {
    "sarcastic": "witty, sarcastic Pinoy videoke DJ and judge; playful barkada roast",
    "hype": "arena high-energy Pinoy videoke hype MC; stadium announcer energy, explosive and celebratory",
    "chill": "relaxed, friendly Pinoy videoke host; warm, smooth and easygoing",
    "roast": "cheeky, savage Pinoy videoke roast judge; playful clean jokes, confident",
}
LANGUAGE_STYLES = {
    "taglish": "natural conversational Tagalog or Taglish code-switching like a Pinoy videoke host; avoid stiff formal Tagalog and translated English",
    "english": "natural English with a playful Filipino flavor",
}
HYPE_ARENA_DIRECTION = (
    "arena stadium hype MC and concert announcer; booming projected voice, explosive excitement, "
    "punchy clipped rhythm, rising intensity, crowd-hyping shouts like introducing a headliner"
)

_TITLE_NOISE_RE = re.compile(
    r"\s*[\(\[\{][^\)\]\}]*\b(official|lyric|lyrics|audio|video|hd|4k|remaster|mv|visualizer|karaoke|version|instrumental)\b[^\)\]\}]*[\)\]\}]",
    re.IGNORECASE,
)
_WHITESPACE_RE = re.compile(r"\s+")

COUNTDOWN_LINES: dict[str, dict[str, tuple[str, ...]]] = {
    "taglish": {
        "sarcastic": (
            "Oh wow, [[chuckle]] si {name} na naman ang susunod na kakanta ng {title}. Sige, [[short-pause]] taya na tayo kung tatama ang tono ngayon!",
            "Next up si {name} para sa kantang {title}. Good luck... [[chuckle]] huwag masyadong kampante, baka pumiyok ka diyan sa unang verse!",
            "Ayan na si {name} para sa kantang {title}. [[short-pause]] Handa na ba ang boses mo, o confidence lang ang dala mo ngayong gabi?",
            "Eto na si {name}, at ang {title} naman ang susunod na birit. [[sigh]] Sana hindi maputol ang hininga mo sa koro!",
            "Pakinggan natin si {name} sa kantang {title}. [[chuckle]] Sana swak ang tono ngayong gabi, hindi 'yung puro sigaw lang!",
            "Susunod na kakanta si {name} ng kantang {title}. Tandaan ang lyrics... [[short-pause]] hindi lang porma ang kailangan dito sa videokehan!",
            "Tara, bigyan natin ng spotlight si {name} sa kantang {title}. [[chuckle]] Ipakita mo kung sino ka, pero huwag kalimutan ang lyrics sa songbook!",
            "Bantay-bantay lang, si {name} na ang kakanta ng {title}. Moment mo na... [[chuckle]] huwag lang masyadong kampante, baka makalimutan ang second verse!",
        ),
        "hype": (
            "Let's go! [[short-pause]] Si {name} na ang susunod na kakanta ng {title}! Ipakita mo ang galing mo, huwag mahiya sa buong barangay!",
            "Mga ka-party, ready na ba kayo?! [[gasp]] Susunod na si {name} at ang kanyang kantang {title}! Lakasan ang energy, buong inuman ang makakasaksi nito ngayon!",
            "Lakasan ang energy! [[short-pause]] Si {name} ang kakanta ng {title}! [[emphasis:Todo-birit]] tayo ngayon, huwag magpahuli sa hype ng mga tropa!",
            "Handa na ba ang lahat?! [[gasp]] Si {name} na ang kakanta ng {title}! Sigawan na natin, tara na sa dance floor at kantahan!",
            "Palakpakan natin si {name} para sa kantang {title}! [[short-pause]] Ipakita ang full energy, mga tropa, huwag magpatalo sa hype!",
            "Next up, si {name} with {title}! [[short-pause]] Buksan na ang dance floor, kantahan na at ang lahat ay sumigaw!",
            "Balik ang party vibes! [[gasp]] Susunod na si {name} at ang kanyang kantang {title}! Let's make some noise, mga tropa, todo na 'to!",
            "All eyes on {name}! [[short-pause]] Susunod na ang kantang {title}! Kantahan na natin, ipakita ang birit na inaabangan ng buong barangay!",
        ),
        "chill": (
            "Relax lang, si {name} ang susunod na kakanta ng {title}. [[short-pause]] Dahan-dahan lang, huminga muna, at enjoyin ang kanta.",
            "Next up si {name} with {title}. [[short-pause]] Smooth lang tayo, walang pressure, basta kumanta ka mula sa puso.",
            "Okay lang, huminga muna, {name}. [[sigh]] {title} ang susunod na kanta, chill lang at huwag masyadong mag-isip, kanta lang.",
            "Dahan-dahan lang, {name}. [[short-pause]] {title} ang kakantahin mo, feel mo lang ang kanta at huwag magmadali.",
            "Chill lang tayo, si {name} na ang susunod na kakanta ng {title}. [[short-pause]] Take your time, walang nagmamadali dito sa inuman.",
            "Handa na si {name} para sa kantang {title}. [[short-pause]] Just go with the flow, okay lang 'yan, walang pressure, basta masaya tayo!",
            "Isang smooth na performance mula kay {name} para sa kantang {title}. [[sigh]] Take it easy, relax lang, at huminga bago umabot sa koro.",
            "Oras na para kay {name} at para sa kantang {title}. [[short-pause]] Relax, huminga, at kumanta mula sa puso, dahan-dahan lang sa bawat linya.",
        ),
        "roast": (
            "Oh, eto na si {name} at ang kantang {title}. [[chuckle]] Sana pumasok ang nota ngayon... hindi lang ang confidence mo!",
            "Aba, si {name} ang susubok sa kantang {title}. Good luck... [[chuckle]] kailangan mo talaga 'yan, lalo na't may pulutan sa handaan!",
            "Narito na si {name} para sa kantang {title}. [[chuckle]] Sana ready ang tonsils mo... hindi lang ang confidence at kapal ng mukha!",
            "Si {name} ang susunod na kakanta ng {title}. [[chuckle]] Baka naman ngayon tumama na ang tono... o pumiyok na naman?",
            "Next up, si {name} at ang kantang {title}. Mikropono, ikaw na ang bahala diyan... [[sigh]] baka kailangan mo ng milagro ngayong gabi!",
            "Handa na ba kayo? [[short-pause]] Si {name} na ang kakanta ng {title}. Sana maganda ang ending... baka maputol ang hininga sa birit!",
            "Eto na ang moment ni {name} sa kantang {title}. [[short-pause]] Pikit-mata na lang tayo at makinig... baka sakaling may himala sa koro!",
            "Si {name} ang susubok sa kantang {title}. Ang lakas ng loob... [[chuckle]] sana kasing lakas din ng boses mo, lalo na sa huling koro!",
        ),
    },
    "english": {
        "sarcastic": (
            "Oh great, it's {name} with {title}. This should be interesting. Good luck!",
            "Next up: {name} sings {title}. Let's see if the notes show up tonight.",
            "And now, {name} would like to sing {title}. We'll see how that goes.",
            "Next up is {name} with {title}. No pressure. Okay, maybe a little.",
            "Here comes {name} singing {title}. Let's hope the high notes are feeling brave.",
            "Take the stage, {name}! {title} is up next. We're all rooting for you. Mostly.",
            "It's {name}'s turn with {title}. The bar is low, folks, so there's room to impress.",
            "Up next, {name} takes on {title}. This is either karaoke gold or a memorable moment.",
        ),
        "hype": (
            "Alright everybody, give it up for {name} singing {title}! Let's go!",
            "Next on stage, {name} with {title}! Turn it up and show us what you've got!",
            "Put your hands together for {name} singing {title}! Let's make it loud!",
            "Are you ready?! Next up, {name} with {title}! Get up and sing along!",
            "Here we go, everyone! {name} is about to light up the stage with {title}!",
            "Give it all you've got, {name}! {title} is next and the crowd is ready!",
            "It's showtime! {name} takes on {title}! Let's hear that energy!",
            "Make some noise for {name} and {title}! Let's blow the roof off!",
        ),
        "chill": (
            "Next up is {name} with {title}. Take it easy and enjoy the vibe.",
            "Here comes {name} singing {title}. Smooth and easy, you got this.",
            "Here's {name} with {title}. Sit back, relax, and enjoy the music.",
            "Next up, {name} sings {title}. Keep it easy and let the song flow.",
            "Time for {name} with {title}. Just a smooth, laid-back karaoke moment.",
            "Welcome, {name}, to the stage with {title}. Take a breath and enjoy every line.",
            "Up next is {name} with {title}. No rush, just sing from a comfortable place.",
            "Let's slow things down for {name} with {title}. Relax and soak it in.",
        ),
        "roast": (
            "Oh boy, {name} is taking on {title}. The mic is brave today.",
            "Next is {name} with {title}. Fingers crossed for the high notes.",
            "Next up, {name} with {title}. The microphone has no idea what's coming.",
            "Here comes {name} to sing {title}. Confidence detected, notes still loading.",
            "It's {name}'s turn with {title}. Let's see if the vocal cords got the memo.",
            "Up next, {name} takes on {title}. We'll call that a bold choice.",
            "Get ready, everyone! {name} is singing {title}. Keep your applause handy.",
            "Next on the mic is {name} with {title}. Hopefully the chorus is their friend.",
        ),
    },
}

SCORE_LINES: dict[str, dict[str, dict[str, tuple[str, ...]]]] = {
    "taglish": {
        "sarcastic": {
            "high": (
                "Aba, ayos ah! [[chuckle]] May autotune ka ba, o sadyang maganda lang [[emphasis:talaga]] ang tono mo ngayong gabi?",
                "Grabe, akalain mo 'yon? [[short-pause]] Hindi lang confidence ang meron ka, may [[emphasis:talento]] ka pala [[emphasis:talaga]]!",
                "Wow, may talento pala talaga, hindi lang lakas ng loob! [[chuckle]] Sana nga hindi lang ngayon?",
                "Okay, baka kailangan na nating mag-alala sa career mo! [[chuckle]] Ang galing e, parang hindi ka nagkakamali ng nota ngayong gabi.",
                "Shesh, ang lakas ng dating, parang propesyonal! [[laugh]] Pero huwag kang masyadong mayabang... baka mawala ang autotune mo bukas.",
            ),
            "mid": (
                "Okay na 'yan, pang-videoke level. [[short-pause]] Next time, tamang nota? Medyo may pag-asa pa naman ang birit mo.",
                "Okay naman! [[chuckle]] Konting practice pa, baka maging peligro pa ang boses mo sa buong barangay.",
                "Hindi pa pang-concert, pero pwede nang ipakita sa barkada. [[short-pause]] Basta huwag masyadong mayabang kapag may pumalakpak.",
                "Medyo okay, konting practice pa, malapit na sa eksena. [[chuckle]] Huwag lang sumuko agad kapag may pumiyok na nota.",
                "Nakaraos naman, may pag-asa pang tumaas. [[short-pause]] Basta't huwag kalimutan ang lyrics at huwag masyadong magmadali sa bawat linya.",
            ),
            "low": (
                "Okay lang 'yan, at least sumubok ka! [[sigh]] Huwag ka lang masyadong mag-alala, may next song pa naman sa songbook.",
                "Okay lang, buhay pa naman ang videoke, try again! [[chuckle]] Basta huwag lang masyadong lumakas ang loob, baka lumakas pa ang piyok mo.",
                "Basta nakapasok ka pa rin sa eksena. [[short-pause]] Okay lang kahit may konting sablay, basta't hindi masyadong masakit sa tenga.",
                "Okay lang, hindi naman 'to audition sa concert. [[sigh]] Basta't nagsaya tayo sa inuman at may natutunan kang konting tono ngayong gabi.",
                "Next time, piliin muna ang kantang kaya, bago ang tapang! [[chuckle]] Baka naman kasi masyadong mahirap ang kanta para sa lalamunan mo ngayon.",
            ),
        },
        "hype": {
            "high": (
                "Yes! [[laugh]] Grabe ang galing talaga! [[short-pause]] Tuloy-tuloy lang ang birit, buong barangay ang sisigaw sa gabi nating ito!",
                "Woohoo! [[gasp]] Solid! Sumigaw na ang buong party! Ipakita ang birit na inaabangan ng mga tropa ngayong gabi!",
                "Grabe, you nailed it! [[short-pause]] Buong party sumisigaw para sa'yo ngayon! [[emphasis:Todo-birit]] ka, huwag mong sayangin ang energy!",
                "Yes yes yes! [[laugh]] Ang bongga ng performance na 'yan! Lakasan pa ang boses at ipakita ang galing sa buong videokehan!",
                "Champion vibes talaga! [[short-pause]] Ituloy mo 'yan! Buong barangay ang humahanga sa birit mo ngayong gabi!",
            ),
            "mid": (
                "Nice one! [[short-pause]] Palakasin pa natin sa susunod! Konting polish pa at todo-birit, papunta ka na sa top ng videokehan!",
                "Good job! [[chuckle]] Malapit na sa perfect! Konting practice pa at lakasan ang boses, baka makuha mo na ang perfect sa susunod!",
                "Great energy! [[short-pause]] Konting polish pa, perfect na! Buong tropa sumisigaw, kaya ituloy lang ang hype hanggang dulo!",
                "Nice work! [[gasp]] Papunta ka na sa top! Lakasan ang boses sa koro at ipakita sa buong inuman kung sino ka!",
                "Solid effort! [[chuckle]] Ituloy lang ang hype! Konting birit pa at sigaw ng tropa, malapit ka nang maging champion ng gabi!",
            ),
            "low": (
                "Okay lang 'yan! [[short-pause]] Basta masaya tayo! Lakasan pa ang energy sa susunod at huwag mahiyang kumanta sa harap ng tropa!",
                "Keep going! [[chuckle]] Next round, mas mataas pa! Huwag sumuko, mahalaga ang lakas ng loob sa videokehan!",
                "Don't worry! [[short-pause]] Basta't buhay ang party, tuloy lang! Konting sigaw pa ng barkada, bumalik ang energy sa susunod na kanta!",
                "Nice try! [[sigh]] Next song, mas sisigla pa tayo! Lakasan ang boses at sumigaw, baka sakaling masungkit na ang perfect sa susunod!",
                "Okay lang! [[short-pause]] Mahalaga ang lakas ng loob at energy! Buong tropa sumusuporta pa rin, kaya todo-birit ulit sa susunod na kanta!",
            ),
        },
        "chill": {
            "high": (
                "Cool lang, ang galing talaga. [[short-pause]] Solid. Parang breezy lang ang dating ng birit mo ngayong gabi.",
                "Nice and smooth. [[short-pause]] Parang breezy lang ang dating. Relaxed ka lang pero sakto pa rin ang bawat nota.",
                "Smooth lang. [[sigh]] Relaxed pero malakas ang dating. Huwag masyadong magmadali sa lyrics, feel mo lang ang kanta.",
                "Ang galing. [[short-pause]] Chill lang pero quality ang performance. Basta't relax ka lang at huminga, kaya mo pang galingan sa susunod.",
                "Solid. [[sigh]] Walang stress, relax lang at galing. Parang nagkakape lang sa kanto habang kumakanta, ang smooth talaga.",
            ),
            "mid": (
                "Relax lang, okay naman ang vibe. [[short-pause]] Konting tono pa at konting confidence, pwede mo nang galingan sa susunod.",
                "Hindi masama. [[chuckle]] Chill lang tayo. Konting practice pa at konting timpla sa boses, ayos na 'yan sa videokehan.",
                "Okay lang. [[sigh]] Smooth ang vibes, pwede pa galingan. Basta't relaxed ka lang at huwag masyadong mag-isip, kanta lang nang kanta.",
                "Chill performance. [[short-pause]] Basta relaxed at masaya. Konting tono pa at konting hiyaw, sakto na 'yan para sa inuman ngayong gabi.",
                "Nice and easy. [[short-pause]] Papunta pa lang sa peak. Huwag magmadali, dahan-dahan lang sa bawat linya, at enjoyin ang kanta.",
            ),
            "low": (
                "Okay lang. [[sigh]] Basta nag-enjoy tayo. Huwag masyadong mag-alala, next time ulit at mas chill pa tayo sa susunod.",
                "Easy lang. [[short-pause]] Next time ulit. Basta't relax ka lang at huminga, walang pressure dito sa videokehan, kanta lang nang kanta.",
                "Relax lang. [[sigh]] Mahalaga, kumanta ka at nag-enjoy. Huwag masyadong mag-alala sa sablay, normal lang 'yan sa videoke.",
                "Okay lang 'yan. [[short-pause]] Chill lang at huwag mag-alala. Konting practice pa at konting tono, pwede ka nang bumawi sa susunod.",
                "Easy vibes lang. [[short-pause]] Next time, mas smooth pa. Basta't nagsaya tayo ngayong gabi, okay na 'yan sa amin.",
            ),
        },
        "roast": {
            "high": (
                "Huy, grabe naman! [[chuckle]] Ang galing mo pala talaga... pero huwag kang masyadong mayabang, baka maubos ang swerte mo sa susunod na videokehan.",
                "Uy, ang lakas ng dating! [[short-pause]] Parang hindi ka na nangangapa sa mikropono, ah... pero aminin mo, may tulong ba ang pulutan diyan?",
                "Hala, sige! [[chuckle]] May ibubuga ka pala... pero huwag ka lang masyadong magyabang, baka mapansin ng kapitbahay na nagpapraktis ka sa banyo.",
                "Aba, ayos ah! [[chuckle]] Hindi ka na sintunado ngayon... baka naman kasi malaki ang dala mong pulutan kaya gumanda ang boses mo.",
                "O, di ba? [[chuckle]] Kaya mo pala kapag hindi ka masyadong nag-iinarte sa mikropono... pero huwag kang masanay, baka maubos ang chamba mo sa barangay.",
            ),
            "mid": (
                "Hmm, pwede na, 'no? [[short-pause]] Hindi masyadong masakit sa tenga... pero huwag kang mag-alala, lasing na rin naman tayong lahat dito sa inuman.",
                "Ay, sakto lang... [[sigh]] parang kumanta ka sa videoke sa kanto na may magandang echo. Pwede pa galingan bago matapos ang gabi.",
                "Sige, okay naman... [[chuckle]] hindi ka pa rin pang-concert, pero sa barangay fiesta, baka matabunan ka lang ng magandang sound system.",
                "Medyo okay, eh... [[short-pause]] kulang pa ng kaunting tono at hiyaw, pero nandiyan na ang effort mo, kaya huwag ka munang mag-resign sa trabaho.",
                "O, pwede na 'yan sa songbook... [[chuckle]] basta huwag ka lang masyadong magyabang, baka maalala ng buong barangay ang huling piyok mo.",
            ),
            "low": (
                "Ay, ano 'yun?! [[gasp]] Parang pumiyok ang mikropono... [[short-pause]] kumain ka muna ng pulutan at ibigay mo na ang songbook sa mga may boses.",
                "Huy, ang lakas ng loob, eh... [[chuckle]] pero sa susunod, piliin mo ang kantang kaya ng lalamunan mo, hindi lang ng puso mo.",
                "Grabe, kanya-kanya naman tayo ng laban... [[sigh]] pero sa ngayon, talo muna tayo, kaya kanta na lang tayo nang sabay-sabay sa susunod.",
                "Well, at least may natutunan tayong lahat... [[chuckle]] lalo na kaming nakinig, kaya next time, magbaon ka ng maraming tubig at konting kahihiyan.",
                "Okay lang 'yan... [[sigh]] basta huwag mo nang ulitin sa harap ng mga tao, lalo na sa may pulutan, baka maubos ang pasensya nila sa'yo.",
            ),
        },
    },
    "english": {
        "sarcastic": {
            "high": (
                "Not bad! Did you secretly use autotune?",
                "Wow! Easy there, save some talent for the rest of us.",
                "Okay, we didn't see that coming.",
                "Fine, we admit it. That was actually good.",
                "Well, well! Someone's been practicing in secret.",
            ),
            "mid": (
                "Not a concert, but karaoke-approved.",
                "Okay. The effort was definitely there.",
                "Respectable, in a very generous kind of way.",
                "Alright. The potential is showing, slowly but surely.",
                "Not bad enough to stop, not good enough to brag.",
            ),
            "low": (
                "Well, at least you tried!",
                "The videoke machine has seen worse. Probably.",
                "Courage is high, pitch is a work in progress.",
                "That was a bold performance, in every sense.",
                "Let's just say the song deserved better.",
            ),
        },
        "hype": {
            "high": (
                "Yes! You absolutely nailed it!",
                "Woohoo! What a performance!",
                "Amazing! The whole room is on their feet!",
                "Yes! That was pure karaoke magic!",
                "You just owned that stage! Incredible!",
            ),
            "mid": (
                "Great job! Keep that energy going!",
                "Nice one! You're getting better!",
                "Awesome effort! You're so close to the top!",
                "Loving the energy! Keep it coming!",
                "Strong performance! One more push to perfect!",
            ),
            "low": (
                "You've got this! Shake it off and go again!",
                "Keep singing! We love the courage!",
                "Don't give up! Every round makes you better!",
                "Way to go for trying! The party loves you anyway!",
                "Nice try! Next one is going to be even bigger!",
            ),
        },
        "chill": {
            "high": (
                "Smooth and easy. Nicely done.",
                "Very nice. Just sit back and enjoy it.",
                "Easy and effortless. That felt good.",
                "Beautifully done. Smooth from start to finish.",
                "Calm and confident. That's the vibe.",
            ),
            "mid": (
                "Chill performance, no stress.",
                "Easy does it. Nice and steady.",
                "No rush. Just a relaxed and pleasant round.",
                "Smooth enough, take your time and enjoy.",
                "Keep it easy. Steady is the way to go.",
            ),
            "low": (
                "No worries, it's all about having fun.",
                "Relax, next one's yours.",
                "Take a breath, it's only karaoke.",
                "No stress, keep it light and have fun.",
                "It's all good, just relax and sing along.",
            ),
        },
        "roast": {
            "high": (
                "Okay, show-off mode activated!",
                "Look at that! Who knew you had it in you?",
                "We came to roast you, not to be impressed!",
                "Alright, we'll allow a little victory dance.",
                "Finally, the talent shows up to match the confidence!",
            ),
            "mid": (
                "Not bad for someone who sings like they mean it.",
                "Alright, the judges are mildly impressed.",
                "We've heard worse, and honestly, that's progress.",
                "Halfway to greatness, if we're being dramatic.",
                "The chorus survived, and so did you.",
            ),
            "low": (
                "At least the mic survived the experience.",
                "Bold choice. Maybe pick an easier song next time.",
                "The karaoke gods have spoken, and they're confused.",
                "At least you gave the neighbors something to talk about.",
                "Well, that's one way to make a lasting impression.",
            ),
        },
    },
}


class TtsSynthesizer(Protocol):
    async def synthesize(
        self,
        text: str,
        *,
        phase: str = "INTRO",
        language: str = "english",
        style: str = "sarcastic",
        gender: str = "male",
    ) -> bytes: ...


@dataclass(frozen=True)
class StoredClip:
    data: bytes
    format: str


def _provider_configured(provider: str) -> bool:
    if provider == "gemini":
        return bool(os.environ.get("GEMINI_API_KEY", "").strip())
    if provider == "cloudflare":
        return bool(
            os.environ.get("CLOUDFLARE_ACCOUNT_ID", "").strip()
            and os.environ.get("CLOUDFLARE_API_TOKEN", "").strip()
        )
    if provider == "edge":
        if edge_tts is None:
            return False
        disabled = os.environ.get("EDGE_TTS_ENABLED", "").strip().lower()
        return disabled not in {"0", "false", "no", "off"}
    if provider == "fish":
        return bool(os.environ.get("FISH_API_KEY", "").strip())
    return False


def ai_dj_available() -> bool:
    disabled = os.environ.get("AI_DJ_ENABLED", "").strip().lower()
    if disabled in {"0", "false", "no", "off"}:
        return False
    return any(_provider_configured(provider) for provider in PROVIDERS)


def _clean_spoken_name(raw: str) -> str:
    cleaned = _WHITESPACE_RE.sub(" ", str(raw or "")).strip()
    cleaned = cleaned.strip("\"'`")
    if not cleaned:
        return "Host"
    return cleaned[:24]


def _clean_spoken_title(raw: str) -> str:
    original = _WHITESPACE_RE.sub(" ", str(raw or "")).strip()
    without_noise = _WHITESPACE_RE.sub(" ", _TITLE_NOISE_RE.sub(" ", original)).strip(
        " -–—|"
    )
    cleaned = without_noise if len(without_noise) >= 2 else original
    cleaned = cleaned.strip("\"'`")
    return cleaned[:96] or "next song"


def _normalize_spoken_punctuation(text: str) -> str:
    normalized = (
        str(text)
        .replace("\u2026", ". ")
        .replace("\u2014", ", ")
        .replace("\u2013", ", ")
    )
    normalized = _WHITESPACE_RE.sub(" ", normalized).strip()
    normalized = re.sub(r"\s+([,.;:!?])", r"\1", normalized)
    normalized = re.sub(r"([.!?])(?:\s*\1)+", r"\1", normalized)
    return normalized


INLINE_TAG_RE = re.compile(r"\[\[([a-z-]+)(?::([^\]]*))?\]\]", re.IGNORECASE)

FISH_INLINE_TAG_MAP = {
    "chuckle": "[chuckling]",
    "laugh": "[laughing]",
    "sigh": "[sighing]",
    "gasp": "[gasping]",
    "short-pause": "[break]",
    "long-pause": "[long-break]",
}

GEMINI_INLINE_TAG_MAP = {
    "chuckle": "<chuckle>",
    "laugh": "<laugh>",
    "sigh": "<sigh>",
    "gasp": "<gasp>",
    "short-pause": "<short pause>",
    "long-pause": "<long pause>",
}

PROVIDER_WORD_OVERRIDES = {
    "fish": {"koro": "chorus", "talento": "talent"},
    "gemini": {"koro": "chorus", "talento": "talent"},
}
PROVIDER_WORD_RE = re.compile(r"\b(koro|talento)\b", re.IGNORECASE)


def _render_provider_words(text: str, provider: str | None) -> str:
    replacements = PROVIDER_WORD_OVERRIDES.get(provider or "")
    if not replacements:
        return text

    def replace(match: re.Match[str]) -> str:
        word = match.group(0)
        replacement = replacements[word.lower()]
        if word.isupper():
            return replacement.upper()
        if word[:1].isupper():
            return replacement[:1].upper() + replacement[1:]
        return replacement

    return PROVIDER_WORD_RE.sub(replace, text)


def _render_inline_tags(text: str, provider: str | None = None) -> str:
    """Translate canonical [[tag]] markers for a TTS provider.

    Fish and Gemini get provider-specific vocal/emphasis tags; every other
    provider (and clean announcement text) gets plain spoken words only.
    """

    def replace(match: re.Match[str]) -> str:
        name = match.group(1).lower()
        argument = (match.group(2) or "").strip()
        if name == "emphasis":
            if not argument:
                return ""
            if provider == "fish":
                return f"<emphasis>{argument}</emphasis>"
            if provider == "gemini":
                return argument.upper()
            return argument
        if provider == "fish":
            return FISH_INLINE_TAG_MAP.get(name, "")
        if provider == "gemini":
            return GEMINI_INLINE_TAG_MAP.get(name, "")
        return ""

    return INLINE_TAG_RE.sub(replace, text)


def _pick_concrete_style(seed: str) -> str:
    digest = hashlib.sha256(seed.encode("utf-8")).hexdigest()
    return STYLES[int(digest[:8], 16) % len(STYLES)]


def resolve_ai_dj_style(
    room: Any,
    phase: str,
    song: Any,
    style: str | None = None,
) -> str:
    raw = style
    if raw is None:
        settings = getattr(room, "settings", None)
        raw = getattr(settings, "ai_dj_style", "") if settings is not None else ""
    requested = str(raw or "").strip().lower()
    if requested in STYLES:
        return requested
    room_code = str(getattr(room, "code", "") or "")
    song_id = str(getattr(song, "id", "") or "")
    return _pick_concrete_style(f"style:{room_code}:{phase}:{song_id}")


def _render_announcement_template(
    phase: str,
    title: str,
    queued_by: str,
    score: int | None,
    *,
    language: str = "english",
    style: str = "sarcastic",
    sequence: int = 0,
) -> str:
    language = language if language in LANGUAGES else "english"
    style = str(style or "").strip().lower()
    if style == "random":
        style = _pick_concrete_style(
            f"build:{phase}:{sequence}:{language}:{title}:{queued_by}"
        )
    elif style not in STYLES:
        style = "sarcastic"
    name = _clean_spoken_name(queued_by)
    spoken_title = _clean_spoken_title(title)
    if phase == "SCORE":
        numeric_score = max(0, min(100, int(score or 0)))
        if numeric_score >= 85:
            tier = "high"
        elif numeric_score >= 55:
            tier = "mid"
        else:
            tier = "low"
        lines = SCORE_LINES[language][style][tier]
        base = int(
            hashlib.sha256(f"score:{language}:{style}:{tier}".encode("utf-8")).hexdigest()[:8],
            16,
        )
        index = (base + int(sequence)) % len(lines)
        return lines[index]
    lines = COUNTDOWN_LINES[language][style]
    base = int(
        hashlib.sha256(f"countdown:{language}:{style}".encode("utf-8")).hexdigest()[:8],
        16,
    )
    index = (base + int(sequence)) % len(lines)
    template = lines[index]
    return template.format(name=name, title=spoken_title)


def build_announcement_text(
    phase: str,
    title: str,
    queued_by: str,
    score: int | None,
    *,
    language: str = "english",
    style: str = "sarcastic",
    sequence: int = 0,
) -> str:
    raw = _render_announcement_template(
        phase,
        title,
        queued_by,
        score,
        language=language,
        style=style,
        sequence=sequence,
    )
    return _normalize_spoken_punctuation(_render_inline_tags(raw, None))


def build_provider_announcement_text(
    phase: str,
    title: str,
    queued_by: str,
    score: int | None,
    *,
    language: str = "english",
    style: str = "sarcastic",
    sequence: int = 0,
    provider: str | None = None,
) -> str:
    raw = _render_announcement_template(
        phase,
        title,
        queued_by,
        score,
        language=language,
        style=style,
        sequence=sequence,
    )
    rendered = _render_inline_tags(_render_provider_words(raw, provider), provider)
    return _normalize_spoken_punctuation(rendered)


def pcm_to_wav(
    pcm: bytes,
    *,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    channels: int = DEFAULT_CHANNELS,
    sample_width: int = 2,
) -> bytes:
    usable = len(pcm) - (len(pcm) % max(1, channels * sample_width))
    if usable <= 0:
        raise RuntimeError("TTS returned empty PCM audio")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(max(1, channels))
        writer.setsampwidth(sample_width)
        writer.setframerate(max(8000, sample_rate))
        writer.writeframes(pcm[:usable])
    return buffer.getvalue()


def _pcm_format_from_mime(mime_type: str) -> tuple[int, int]:
    rate_match = re.search(r"rate=(\d+)", mime_type, re.IGNORECASE)
    channel_match = re.search(r"channels=(\d+)", mime_type, re.IGNORECASE)
    sample_rate = int(rate_match.group(1)) if rate_match else DEFAULT_SAMPLE_RATE
    channels = int(channel_match.group(1)) if channel_match else DEFAULT_CHANNELS
    return sample_rate, channels


def detect_audio_format(data: bytes) -> str | None:
    if data[:4] == b"RIFF":
        return "wav"
    if data[:3] == b"ID3":
        return "mp3"
    if len(data) >= 2 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0:
        return "mp3"
    return None


def _gemini_style(phase: str, language: str, style: str, gender: str) -> str:
    phase_part = (
        "punchy score reaction"
        if phase == "SCORE"
        else "punchy next-singer introduction"
    )
    gender_part = "male host voice" if gender == "male" else "female host voice"
    if style == "hype":
        return (
            f"{HYPE_ARENA_DIRECTION}; {gender_part}; {LANGUAGE_STYLES[language]}; "
            f"{phase_part}, high-energy arena delivery, loud and expressive for TTS"
        )
    return (
        f"{PERSONA_STYLES[style]}; {gender_part}; {LANGUAGE_STYLES[language]}; "
        f"{phase_part}, high-energy, easy to read out loud for TTS"
    )


class GeminiTtsError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class GeminiTtsSynthesizer:
    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        voice_name: str | None = None,
        *,
        client: httpx.AsyncClient | None = None,
    ):
        self.api_key = (api_key or os.environ.get("GEMINI_API_KEY", "")).strip()
        self.model = (
            model or os.environ.get("AI_DJ_GEMINI_MODEL") or DEFAULT_GEMINI_MODEL
        ).strip()
        override = (
            voice_name or os.environ.get("AI_DJ_GEMINI_VOICE") or ""
        ).strip()
        self.voice_override = override
        self.voice = f"gemini:{self.model}:{override or 'dynamic'}"
        self._client = client

    def _voice_name(self, style: str, gender: str) -> str:
        if self.voice_override:
            return self.voice_override
        gender_map = GEMINI_VOICES.get(gender, GEMINI_VOICES["female"])
        return gender_map.get(style, gender_map["sarcastic"])

    def cache_identity(
        self,
        *,
        phase: str,
        language: str,
        style: str,
        gender: str,
    ) -> str:
        voice_name = self._voice_name(style, gender)
        return f"gemini:{self.model}:{voice_name}:{language}:{style}:{gender}:{phase}"

    async def synthesize(
        self,
        text: str,
        *,
        phase: str = "INTRO",
        language: str = "english",
        style: str = "sarcastic",
        gender: str = "male",
    ) -> bytes:
        if not self.api_key:
            raise GeminiTtsError("GEMINI_API_KEY is not configured")
        language = language if language in LANGUAGES else "english"
        style = style if style in STYLES else "sarcastic"
        gender = gender if gender in GENDERS else "male"
        voice_name = self._voice_name(style, gender)
        url = (
            "https://generativelanguage.googleapis.com/v1beta/models/"
            f"{self.model}:generateContent"
        )
        speech_style = _gemini_style(phase, language, style, gender)
        payload = {
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {
                            "text": text,
                            "speechMetadata": {"style": speech_style},
                        }
                    ],
                }
            ],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {
                        "prebuiltVoiceConfig": {"voiceName": voice_name}
                    }
                },
            },
        }
        headers = {
            "x-goog-api-key": self.api_key,
            "Content-Type": "application/json",
        }
        if self._client is not None:
            response = await self._client.post(url, json=payload, headers=headers)
        else:
            async with httpx.AsyncClient(timeout=SYNTH_TIMEOUT_SECONDS) as client:
                response = await client.post(url, json=payload, headers=headers)
        if response.status_code >= 400:
            raise GeminiTtsError(
                f"Gemini TTS request failed ({response.status_code})",
                status_code=response.status_code,
            )
        data = response.json()
        return self._extract_audio(data)

    @staticmethod
    def _extract_audio(data: dict[str, Any]) -> bytes:
        candidates = data.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            raise GeminiTtsError("Gemini TTS returned no candidates")
        content = candidates[0].get("content") if isinstance(candidates[0], dict) else None
        parts = content.get("parts") if isinstance(content, dict) else None
        if not isinstance(parts, list):
            raise GeminiTtsError("Gemini TTS returned no content parts")
        for part in parts:
            if not isinstance(part, dict):
                continue
            inline = part.get("inlineData") or part.get("inline_data")
            if not isinstance(inline, dict):
                continue
            encoded = inline.get("data")
            if not isinstance(encoded, str) or not encoded:
                continue
            raw = base64.b64decode(encoded)
            mime_type = str(inline.get("mimeType") or inline.get("mime_type") or "")
            if raw[:4] == b"RIFF":
                return raw
            sample_rate, channels = _pcm_format_from_mime(mime_type)
            return pcm_to_wav(raw, sample_rate=sample_rate, channels=channels)
        raise GeminiTtsError("Gemini TTS returned no audio data")


class CloudflareTtsError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class CloudflareTtsSynthesizer:
    def __init__(
        self,
        account_id: str | None = None,
        api_token: str | None = None,
        model: str | None = None,
        speaker: str | None = None,
        *,
        client: httpx.AsyncClient | None = None,
    ):
        self.account_id = (
            account_id or os.environ.get("CLOUDFLARE_ACCOUNT_ID", "")
        ).strip()
        self.api_token = (
            api_token or os.environ.get("CLOUDFLARE_API_TOKEN", "")
        ).strip()
        self.model = (
            model or os.environ.get("CLOUDFLARE_TTS_MODEL") or DEFAULT_CLOUDFLARE_MODEL
        ).strip()
        self.speaker_override = (
            speaker or os.environ.get("CLOUDFLARE_TTS_SPEAKER") or ""
        ).strip()
        self.voice = f"cloudflare:{self.model}:{self.speaker_override or 'dynamic'}"
        self._client = client

    def _speaker(self, style: str, gender: str) -> str:
        if self.speaker_override:
            return self.speaker_override
        gender_map = CLOUDFLARE_SPEAKERS.get(gender, CLOUDFLARE_SPEAKERS["female"])
        return gender_map.get(style, gender_map["sarcastic"])

    def cache_identity(
        self,
        *,
        phase: str,
        language: str,
        style: str,
        gender: str,
    ) -> str:
        speaker = self._speaker(style, gender)
        return f"cloudflare:{self.model}:{speaker}:{language}:{style}:{gender}:{phase}"

    async def synthesize(
        self,
        text: str,
        *,
        phase: str = "INTRO",
        language: str = "english",
        style: str = "sarcastic",
        gender: str = "male",
    ) -> bytes:
        if not self.account_id or not self.api_token:
            raise CloudflareTtsError(
                "CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN are required"
            )
        style = style if style in STYLES else "sarcastic"
        gender = gender if gender in GENDERS else "male"
        speaker = self._speaker(style, gender)
        url = (
            "https://api.cloudflare.com/client/v4/accounts/"
            f"{self.account_id}/ai/run/{self.model}"
        )
        headers = {
            "Authorization": f"Bearer {self.api_token}",
            "Content-Type": "application/json",
            "Accept": "audio/mpeg, application/json",
        }
        payload = {
            "text": text,
            "speaker": speaker,
            "encoding": "mp3",
        }
        if self._client is not None:
            response = await self._client.post(url, json=payload, headers=headers)
        else:
            async with httpx.AsyncClient(timeout=SYNTH_TIMEOUT_SECONDS) as client:
                response = await client.post(url, json=payload, headers=headers)
        if response.status_code >= 400:
            raise CloudflareTtsError(
                f"Cloudflare TTS request failed ({response.status_code})",
                status_code=response.status_code,
            )
        return self._extract_audio(response)

    @staticmethod
    def _extract_audio(response: httpx.Response) -> bytes:
        raw = response.content
        if raw and detect_audio_format(raw) is not None:
            return raw
        content_type = response.headers.get("content-type", "").lower()
        if "json" in content_type or raw[:1] in (b"{", b"["):
            try:
                data = response.json()
            except Exception as exc:  # noqa: BLE001
                raise CloudflareTtsError("Cloudflare TTS returned invalid JSON") from exc
            found = _extract_base64_audio(data)
            if found is not None:
                return found
        raise CloudflareTtsError("Cloudflare TTS returned no audio")


def _extract_base64_audio(value: Any) -> bytes | None:
    if isinstance(value, dict):
        for key in ("result", "audio", "audio_base64", "base64", "data"):
            if key in value:
                found = _extract_base64_audio(value[key])
                if found is not None:
                    return found
        return None
    if isinstance(value, list):
        for item in value:
            found = _extract_base64_audio(item)
            if found is not None:
                return found
        return None
    if isinstance(value, str) and len(value) >= 16:
        try:
            raw = base64.b64decode(value)
        except Exception:
            return None
        if detect_audio_format(raw) is not None:
            return raw
    return None


def _seconds_until_utc_midnight() -> float:
    now = datetime.now(timezone.utc)
    tomorrow = (now + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return max(60.0, (tomorrow - now).total_seconds())


class EdgeTtsError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


if _EDGE_TTS_IMPORTS_OK and edge_tts is not None:

    class _HighQualityEdgeCommunicate(edge_tts.Communicate):
        """Edge Read Aloud communicator requesting the 96 kbps MP3 stream."""

        async def _Communicate__stream(self):  # type: ignore[no-untyped-def]
            async def send_command_request() -> None:
                await websocket.send_str(
                    f"X-Timestamp:{date_to_string()}\r\n"
                    "Content-Type:application/json; charset=utf-8\r\n"
                    "Path:speech.config\r\n\r\n"
                    '{"context":{"synthesis":{"audio":{"metadataoptions":{'
                    '"sentenceBoundaryEnabled":"false","wordBoundaryEnabled":"false"'
                    "},"
                    f'"outputFormat":"{EDGE_TTS_OUTPUT_FORMAT}"'
                    "}}}}\r\n"
                )

            async def send_ssml_request() -> None:
                await websocket.send_str(
                    ssml_headers_plus_data(
                        connect_id(),
                        date_to_string(),
                        mkssml(
                            self.tts_config,
                            self.state["partial_text"],
                        ),
                    )
                )

            audio_was_received = False
            turn_ended = False
            received_paths: list[str] = []
            async with (
                aiohttp.ClientSession(
                    connector=self.connector,
                    connector_owner=self.connector is None,
                    trust_env=True,
                    timeout=self.session_timeout,
                ) as session,
                session.ws_connect(
                    f"{WSS_URL}&ConnectionId={connect_id()}"
                    f"&Sec-MS-GEC={DRM.generate_sec_ms_gec()}"
                    f"&Sec-MS-GEC-Version={SEC_MS_GEC_VERSION}",
                    compress=15,
                    proxy=self.proxy,
                    headers=DRM.headers_with_muid(WSS_HEADERS),
                    ssl=SSL_CTX,
                    **ws_receive_timeout(self.receive_timeout),
                ) as websocket,
            ):
                await send_command_request()
                await send_ssml_request()
                async for received in websocket:
                    if received.type == aiohttp.WSMsgType.TEXT:
                        encoded_data: bytes = received.data.encode("utf-8")
                        parameters, _data = get_headers_and_data(
                            encoded_data, encoded_data.find(b"\r\n\r\n")
                        )
                        path = parameters.get(b"Path", None)
                        if path is not None:
                            received_paths.append(
                                path.decode("utf-8", "replace")
                            )
                        if path == b"audio.metadata":
                            continue
                        if path == b"turn.end":
                            turn_ended = True
                            break
                        if path not in (b"response", b"turn.start"):
                            raise UnknownResponse("Unknown path received")
                    elif received.type == aiohttp.WSMsgType.BINARY:
                        if len(received.data) < 2:
                            raise UnexpectedResponse(
                                "We received a binary message, but it is missing the header length."
                            )
                        header_length = int.from_bytes(
                            received.data[:2], "big"
                        )
                        if header_length > len(received.data):
                            raise UnexpectedResponse(
                                "The header length is greater than the length of the data."
                            )
                        parameters, data = get_headers_and_data(
                            received.data, header_length
                        )
                        if parameters.get(b"Path") != b"audio":
                            raise UnexpectedResponse(
                                "Received binary message, but the path is not audio."
                            )
                        content_type = parameters.get(b"Content-Type", None)
                        if content_type not in (b"audio/mpeg", None):
                            raise UnexpectedResponse(
                                "Received binary message, but with an unexpected Content-Type."
                            )
                        if content_type is None:
                            if len(data) == 0:
                                continue
                            raise UnexpectedResponse(
                                "Received binary message with no Content-Type, but with data."
                            )
                        if len(data) == 0:
                            raise UnexpectedResponse(
                                "Received binary message, but it is missing the audio data."
                            )
                        audio_was_received = True
                        yield {"type": "audio", "data": data}
                    elif received.type == aiohttp.WSMsgType.ERROR:
                        raise WebSocketError(
                            received.data
                            if received.data
                            else "Unknown error"
                        )
                check_response(
                    tuple(received_paths),
                    turn_ended=turn_ended,
                    audio_was_received=audio_was_received,
                    close_code=websocket.close_code,
                )

else:  # pragma: no cover - edge-tts not installed
    _HighQualityEdgeCommunicate = None


def _create_edge_communicate(
    text: str, voice: str, rate: str, pitch: str
):
    if edge_tts is None:
        raise EdgeTtsError("edge-tts is not installed")
    if (
        edge_tts is not _EDGE_TTS_MODULE
        or _HighQualityEdgeCommunicate is None
    ):
        return edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
    return _HighQualityEdgeCommunicate(text, voice, rate=rate, pitch=pitch)


def _edge_error_status(exc: Exception) -> int | None:
    status = getattr(exc, "status_code", None) or getattr(exc, "status", None)
    message = str(exc)
    if status is None and (
        "429" in message or "too many requests" in message.lower()
    ):
        status = 429
    return status


class EdgeTtsSynthesizer:
    """Microsoft Edge online neural voices via the unofficial edge-tts client."""

    def __init__(self, voice: str | None = None):
        self.voice_override = (
            voice or os.environ.get("AI_DJ_EDGE_VOICE") or ""
        ).strip()
        self.voice = f"edge:{self.voice_override or 'dynamic'}"

    def _voice_name(self, language: str, style: str, gender: str) -> str:
        if self.voice_override:
            return self.voice_override
        voices = EDGE_VOICES.get(language, EDGE_VOICES["english"])
        return voices.get(gender, voices["male"])

    def cache_identity(
        self,
        *,
        phase: str,
        language: str,
        style: str,
        gender: str,
    ) -> str:
        voice = self._voice_name(language, style, gender)
        return f"edge:{voice}:{language}:{style}:{gender}:{phase}"

    async def _synthesize_once(
        self,
        text: str,
        voice: str,
        rate: str,
        pitch: str,
    ) -> bytes:
        async def collect(communicate: Any) -> bytes:
            audio = bytearray()
            async for chunk in communicate.stream():
                if not isinstance(chunk, dict) or chunk.get("type") != "audio":
                    continue
                data = chunk.get("data")
                if data:
                    audio.extend(data)
            return bytes(audio)

        communicate: Any = None
        try:
            try:
                communicate = _create_edge_communicate(text, voice, rate, pitch)
                return await collect(communicate)
            except Exception as high_exc:  # noqa: BLE001
                fallback_types: tuple[type[BaseException], ...] = ()
                if _EDGE_TTS_IMPORTS_OK:
                    fallback_types = (
                        ConnectionClosedBeforeAudio,
                        NoAudioReceived,
                        UnexpectedResponse,
                    )
                if (
                    fallback_types
                    and isinstance(high_exc, fallback_types)
                    and isinstance(communicate, _HighQualityEdgeCommunicate)
                    and edge_tts is _EDGE_TTS_MODULE
                ):
                    communicate = edge_tts.Communicate(
                        text, voice, rate=rate, pitch=pitch
                    )
                    return await collect(communicate)
                raise
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise EdgeTtsError(
                f"Edge TTS request failed: {exc}",
                status_code=_edge_error_status(exc),
            ) from exc

    async def synthesize(
        self,
        text: str,
        *,
        phase: str = "INTRO",
        language: str = "english",
        style: str = "sarcastic",
        gender: str = "male",
    ) -> bytes:
        if edge_tts is None:
            raise EdgeTtsError("edge-tts is not installed")
        language = language if language in LANGUAGES else "english"
        style = style if style in STYLES else "sarcastic"
        gender = gender if gender in GENDERS else "male"
        voice = self._voice_name(language, style, gender)
        rate, pitch = EDGE_STYLE_PARAMS.get(style, EDGE_STYLE_PARAMS["sarcastic"])

        for attempt in range(1, EDGE_TTS_MAX_ATTEMPTS + 1):
            try:
                payload = await self._synthesize_once(text, voice, rate, pitch)
                if not payload or detect_audio_format(payload) != "mp3":
                    raise EdgeTtsError("Edge TTS returned no playable audio")
                return payload
            except asyncio.CancelledError:
                raise
            except EdgeTtsError as exc:
                status = exc.status_code
                transient = status is None or status >= 500
                if not transient or attempt >= EDGE_TTS_MAX_ATTEMPTS:
                    raise
                logger.info(
                    "Edge TTS attempt %s/%s failed (%s); retrying",
                    attempt,
                    EDGE_TTS_MAX_ATTEMPTS,
                    exc,
                )
                await asyncio.sleep(EDGE_TTS_RETRY_DELAY_SECONDS)
        raise EdgeTtsError("Edge TTS returned no playable audio")


class FishTtsError(RuntimeError):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class FishTtsSynthesizer:
    """Fish Audio S3 Pro (free tier by default) via the Fish REST API."""

    default_audio_format = "mp3"
    # Fish's free model can take 20s+ for a longer expressive line.
    synthesis_timeout_seconds = 30.0

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        voice_id: str | None = None,
        voice_id_female: str | None = None,
        voice_id_male: str | None = None,
        *,
        client: httpx.AsyncClient | None = None,
    ):
        self.api_key = (api_key or os.environ.get("FISH_API_KEY", "")).strip()
        self.model = (
            model or os.environ.get("AI_DJ_FISH_MODEL") or DEFAULT_FISH_MODEL
        ).strip() or DEFAULT_FISH_MODEL
        shared_voice = (
            voice_id or os.environ.get("AI_DJ_FISH_VOICE_ID") or ""
        ).strip()
        self.voice_id = shared_voice
        shared_by_gender = {"female": shared_voice, "male": shared_voice}
        if shared_voice:
            # A legacy shared env holding one of the built-in voices (the old
            # single female setup) only pins that gender so the other gender
            # still gets its own built-in voice. Other shared IDs apply to both.
            for gender, default_voice_id in DEFAULT_FISH_VOICE_IDS.items():
                if shared_voice == default_voice_id:
                    other = "male" if gender == "female" else "female"
                    shared_by_gender[other] = ""
        self.voice_ids = {
            "female": (
                voice_id_female
                or os.environ.get("AI_DJ_FISH_VOICE_ID_FEMALE")
                or shared_by_gender["female"]
                or DEFAULT_FISH_VOICE_IDS["female"]
            ).strip(),
            "male": (
                voice_id_male
                or os.environ.get("AI_DJ_FISH_VOICE_ID_MALE")
                or shared_by_gender["male"]
                or DEFAULT_FISH_VOICE_IDS["male"]
            ).strip(),
        }
        self.voice = (
            f"fish:{self.model}:{self.voice_ids['female']}:"
            f"{self.voice_ids['male']}"
        )
        self._client = client

    def _voice_id_for(self, gender: str) -> str:
        return self.voice_ids.get(gender, self.voice_id)

    def cache_identity(
        self,
        *,
        phase: str,
        language: str,
        style: str,
        gender: str,
    ) -> str:
        voice_id = self._voice_id_for(gender) or "default"
        return (
            f"fish:{self.model}:{voice_id}:"
            f"{language}:{style}:{gender}:{phase}"
        )

    @staticmethod
    def _directed_text(text: str, style: str, phase: str) -> tuple[str, float]:
        phase_key = "score" if str(phase).upper() == "SCORE" else "countdown"
        directions = FISH_PHASE_DIRECTIONS[phase_key]
        cue = directions.get(style, directions["sarcastic"])
        speed = FISH_STYLE_SPEEDS.get(style, FISH_STYLE_SPEEDS["sarcastic"])
        emphasized = FISH_EMPHASIS_RE.sub(
            r"<emphasis>\1</emphasis>", text
        )
        return f"{cue} {emphasized}", speed

    async def _request_once(self, payload: dict[str, Any]) -> bytes:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "model": self.model,
        }
        if self._client is not None:
            response = await self._client.post(
                FISH_API_URL, json=payload, headers=headers
            )
        else:
            async with httpx.AsyncClient(timeout=self.synthesis_timeout_seconds) as client:
                response = await client.post(
                    FISH_API_URL, json=payload, headers=headers
                )
        if response.status_code >= 400:
            detail = ""
            try:
                body = response.json()
                if isinstance(body, dict):
                    detail = str(body.get("message") or body.get("error") or "").strip()
            except ValueError:
                detail = ""
            suffix = f": {detail}" if detail else ""
            raise FishTtsError(
                f"Fish Audio TTS request failed ({response.status_code}){suffix}",
                status_code=response.status_code,
            )
        return response.content

    async def synthesize(
        self,
        text: str,
        *,
        phase: str = "INTRO",
        language: str = "english",
        style: str = "sarcastic",
        gender: str = "male",
    ) -> bytes:
        if not self.api_key:
            raise FishTtsError("FISH_API_KEY is not configured")
        language = language if language in LANGUAGES else "english"
        style = style if style in STYLES else "sarcastic"
        gender = gender if gender in GENDERS else "male"
        directed_text, speed = self._directed_text(text, style, phase)
        payload: dict[str, Any] = {
            "text": directed_text,
            "format": "mp3",
            "mp3_bitrate": 128,
            "normalize": True,
            "prosody": {"speed": speed, "volume": 0},
        }
        voice_id = self._voice_id_for(gender)
        if voice_id:
            payload["reference_id"] = voice_id
        lowered_text = text.lower()
        if language == "taglish" and any(
            item["key"] in lowered_text for item in FISH_PRONUNCIATION_ITEMS
        ):
            payload["pronunciation_dictionary"] = [
                {"items": [dict(item) for item in FISH_PRONUNCIATION_ITEMS]}
            ]

        for attempt in range(1, FISH_MAX_ATTEMPTS + 1):
            try:
                payload_bytes = await self._request_once(payload)
                if not payload_bytes or detect_audio_format(payload_bytes) != "mp3":
                    raise FishTtsError("Fish Audio returned no playable audio")
                return payload_bytes
            except asyncio.CancelledError:
                raise
            except FishTtsError as exc:
                status = exc.status_code
                transient = status is None or status == 429 or status >= 500
                if not transient or attempt >= FISH_MAX_ATTEMPTS:
                    raise
                logger.info(
                    "Fish Audio TTS attempt %s/%s failed (%s); retrying",
                    attempt,
                    FISH_MAX_ATTEMPTS,
                    exc,
                )
                await asyncio.sleep(FISH_RETRY_DELAY_SECONDS)
            except Exception as exc:  # noqa: BLE001
                wrapped = FishTtsError(f"Fish Audio TTS request failed: {exc}")
                if attempt >= FISH_MAX_ATTEMPTS:
                    raise wrapped from exc
                logger.info(
                    "Fish Audio TTS attempt %s/%s failed (%s); retrying",
                    attempt,
                    FISH_MAX_ATTEMPTS,
                    wrapped,
                )
                await asyncio.sleep(FISH_RETRY_DELAY_SECONDS)
        raise FishTtsError("Fish Audio returned no playable audio")


def default_synthesizers() -> dict[str, TtsSynthesizer]:
    disabled = os.environ.get("AI_DJ_ENABLED", "").strip().lower()
    if disabled in {"0", "false", "no", "off"}:
        return {}
    synthesizers: dict[str, TtsSynthesizer] = {}
    if _provider_configured("gemini"):
        synthesizers["gemini"] = GeminiTtsSynthesizer()
    if _provider_configured("cloudflare"):
        synthesizers["cloudflare"] = CloudflareTtsSynthesizer()
    if _provider_configured("edge"):
        synthesizers["edge"] = EdgeTtsSynthesizer()
    if _provider_configured("fish"):
        synthesizers["fish"] = FishTtsSynthesizer()
    return synthesizers


def default_synthesizer() -> TtsSynthesizer | None:
    synthesizers = default_synthesizers()
    if "fish" in synthesizers:
        return synthesizers["fish"]
    if "gemini" in synthesizers:
        return synthesizers["gemini"]
    if "cloudflare" in synthesizers:
        return synthesizers["cloudflare"]
    if "edge" in synthesizers:
        return synthesizers["edge"]
    return None


class AiDjService:
    """Generates and caches short AI DJ clips across TTS providers."""

    def __init__(
        self,
        synthesizers: dict[str, TtsSynthesizer] | TtsSynthesizer | None = None,
        *,
        device_enabled: bool | None = None,
    ):
        if isinstance(synthesizers, dict):
            self.synthesizers = dict(synthesizers)
        elif synthesizers is not None:
            self.synthesizers = {"gemini": synthesizers}
        else:
            self.synthesizers = {}
        if device_enabled is None:
            disabled = os.environ.get("AI_DJ_ENABLED", "").strip().lower()
            device_enabled = disabled not in {"0", "false", "no", "off"}
        self.device_enabled = bool(device_enabled)
        self._clips: OrderedDict[str, StoredClip] = OrderedDict()
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._prewarm_tasks: dict[str, asyncio.Task[None]] = {}
        self._prewarm_attempted: OrderedDict[str, None] = OrderedDict()
        self._provider_blocked_until: dict[str, float] = {}
        self.on_generation_failed: Any = None

    @property
    def available(self) -> bool:
        return self.device_enabled or bool(self.synthesizers)

    def _provider_blocked(self, provider: str) -> bool:
        until = self._provider_blocked_until.get(provider)
        if until is None:
            return False
        if time.monotonic() >= until:
            self._provider_blocked_until.pop(provider, None)
            return False
        return True

    def _note_provider_error(self, provider: str, exc: Exception) -> None:
        status = getattr(exc, "status_code", None)
        message = str(exc).lower()
        quota_error = status in {402, 429} or any(
            term in message
            for term in (
                "quota",
                "neuron",
                "rate limit",
                "rate-limit",
                "resource exhausted",
                "too many requests",
            )
        )
        if not quota_error:
            return
        if provider in {"edge", "fish"}:
            cooldown = (
                FISH_RATE_LIMIT_COOLDOWN_SECONDS
                if provider == "fish"
                else EDGE_RATE_LIMIT_COOLDOWN_SECONDS
            )
            self._provider_blocked_until[provider] = time.monotonic() + cooldown
            logger.warning(
                "AI DJ provider %s cooling down for %ss: %s",
                provider,
                cooldown,
                exc,
            )
            return
        self._provider_blocked_until[provider] = (
            time.monotonic() + _seconds_until_utc_midnight()
        )
        logger.warning(
            "AI DJ provider %s paused until quota reset: %s", provider, exc
        )

    def _notify_generation_failed(self, room: Any, key: str | None = None) -> None:
        callback = self.on_generation_failed
        if callback is None:
            return
        try:
            callback(room, key)
        except Exception:  # noqa: BLE001
            logger.exception("AI DJ generation failure callback failed")

    def provider_available(self, provider: str) -> bool:
        if provider == DEVICE_PROVIDER:
            return self.device_enabled
        return provider in self.synthesizers and not self._provider_blocked(provider)

    def provider_quota_blocked(self, provider: str) -> bool:
        return provider in PROVIDERS and self._provider_blocked(provider)

    def capabilities(self) -> AiDjCapabilities:
        return AiDjCapabilities(
            providers=[
                AiDjProviderCapability(
                    id=provider,
                    label=PROVIDER_LABELS[provider],
                    available=self.provider_available(provider),
                    languages=list(PROVIDER_LANGUAGES[provider]),
                    genders=list(PROVIDER_GENDERS[provider]),
                    quota_blocked=self.provider_quota_blocked(provider),
                )
                for provider in ALL_PROVIDERS
            ],
            languages=list(LANGUAGES),
            styles=list(STYLE_OPTIONS),
            genders=list(GENDERS),
            phases=list(PHASE_MODES),
        )

    def resolve_synthesizer(
        self,
        provider: str,
        language: str,
    ) -> tuple[str | None, TtsSynthesizer | None]:
        if provider == "auto":
            order = ("gemini",) if language == "taglish" else ("cloudflare", "gemini")
        elif provider == "gemini":
            order = ("gemini", "cloudflare") if language == "english" else ("gemini",)
        elif provider == "cloudflare":
            order = ("cloudflare", "gemini")
        elif provider == "edge":
            order = ("edge",)
        elif provider == "fish":
            order = ("fish",)
        else:
            return None, None
        for candidate in order:
            if (
                candidate in self.synthesizers
                and not self._provider_blocked(candidate)
                and language in PROVIDER_LANGUAGES[candidate]
            ):
                return candidate, self.synthesizers[candidate]
        return None, None

    def get_clip(self, clip_id: str) -> StoredClip | None:
        clip = self._clips.get(clip_id)
        if clip is not None:
            self._clips.move_to_end(clip_id)
        return clip

    def _store_clip(self, clip_id: str, data: bytes, audio_format: str) -> None:
        self._clips[clip_id] = StoredClip(data=data, format=audio_format)
        self._clips.move_to_end(clip_id)
        while len(self._clips) > MAX_CLIPS:
            self._clips.popitem(last=False)

    def _clip_id(
        self,
        text: str,
        phase: str,
        provider_id: str,
        synth: TtsSynthesizer,
        language: str,
        style: str,
        gender: str,
    ) -> str:
        identity_fn = getattr(synth, "cache_identity", None)
        if callable(identity_fn):
            identity = str(
                identity_fn(
                    phase=phase,
                    language=language,
                    style=style,
                    gender=gender,
                )
            )
        else:
            identity = str(getattr(synth, "voice", "tts"))
            identity = f"{identity}:{language}:{style}:{gender}"
        phase_group = "score" if phase == "SCORE" else "countdown"
        key = f"{provider_id}:{identity}:{phase_group}:{text}"
        return hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]

    @staticmethod
    def _room_key(room: Any, provider_id: str) -> str:
        song = room.now_playing
        settings = room.settings
        score_part = str(room.score) if room.phase == "SCORE" else ""
        return (
            f"{provider_id}:{settings.ai_dj_language}:{settings.ai_dj_style}:"
            f"{settings.ai_dj_gender}:{room.phase}:{song.id}:{score_part}"
        )

    @staticmethod
    def _room_settings(room: Any) -> tuple[str, str, str, str]:
        settings = room.settings
        language = (
            settings.ai_dj_language
            if settings.ai_dj_language in LANGUAGES
            else DEFAULT_LANGUAGE
        )
        style = resolve_ai_dj_style(
            room,
            getattr(room, "phase", ""),
            getattr(room, "now_playing", None),
        )
        gender = settings.ai_dj_gender if settings.ai_dj_gender in GENDERS else "male"
        provider = settings.ai_dj_provider or DEFAULT_PROVIDER
        return provider, language, style, gender

    @staticmethod
    def _phase_allowed(room: Any, phase: str | None = None) -> bool:
        mode = getattr(room.settings, "ai_dj_phases", "both") or "both"
        target = phase or room.phase
        if mode == "countdown":
            return target in COUNTDOWN_PHASES
        if mode == "score":
            return target == "SCORE"
        return True

    def announcement_ready(self, room: Any) -> bool:
        """Whether this phase's announcement is already cached/preloaded.

        Device Voice needs no network synthesis and is always ready. Online
        providers are ready only when the prewarmed clip is already cached.
        """
        if not self.available:
            return False
        song = getattr(room, "now_playing", None)
        phase = getattr(room, "phase", None)
        if song is None or phase not in DJ_PHASES or not self._phase_allowed(room):
            return False
        provider, language, style, gender = self._room_settings(room)
        device_mode = (
            provider == DEVICE_PROVIDER
            and self.device_enabled
            and language in PROVIDER_LANGUAGES[DEVICE_PROVIDER]
        )
        if device_mode:
            return True
        provider_id, synth = self.resolve_synthesizer(provider, language)
        if provider_id is None or synth is None:
            return False
        text = build_announcement_text(
            phase,
            song.title,
            song.added_by,
            room.score,
            language=language,
            style=style,
            sequence=song.added_order,
        )
        clip_id = self._clip_id(
            text, phase, provider_id, synth, language, style, gender
        )
        return self.get_clip(clip_id) is not None

    def ensure_room(self, room: Any) -> None:
        if not self.available:
            return
        provider, language, style, gender = self._room_settings(room)
        song = room.now_playing
        device_mode = (
            provider == DEVICE_PROVIDER
            and self.device_enabled
            and language in PROVIDER_LANGUAGES[DEVICE_PROVIDER]
        )
        if device_mode:
            provider_id: str | None = DEVICE_PROVIDER
            synth: TtsSynthesizer | None = None
        else:
            provider_id, synth = self.resolve_synthesizer(provider, language)
        existing = self._tasks.get(room.code)
        if (
            provider in {"edge", "fish"}
            and provider_id is None
            and room.settings.ai_dj_enabled
            and self.provider_quota_blocked(provider)
            and provider in self.synthesizers
        ):
            # Edge and Fish are manual-only transient rate limits; cooling down
            # must not disable the room's AI DJ or leave its countdown pre-held.
            if existing is not None:
                self._cancel_task(room.code)
            self._notify_generation_failed(room, room.dj_key)
            return
        if (
            provider in {"auto", *PROVIDERS}
            and provider_id is None
            and room.settings.ai_dj_enabled
            and song is not None
        ):
            if existing is not None:
                self._cancel_task(room.code)
            room.settings.ai_dj_enabled = False
            room.dj_announcement = None
            room.dj_key = None
            room.dirty = True
            self._notify_generation_failed(room)
            return
        if getattr(room, "dj_skip_announcement", False):
            if existing is not None:
                self._cancel_task(room.code)
            return
        eligible = (
            bool(room.settings.ai_dj_enabled)
            and room.phase in DJ_PHASES
            and self._phase_allowed(room)
            and song is not None
            and provider_id is not None
            and (device_mode or synth is not None)
        )
        if not eligible:
            if existing is not None:
                self._cancel_task(room.code)
        else:
            assert provider_id is not None
            key = self._room_key(room, provider_id)
            if room.dj_key != key:
                if existing is not None:
                    self._cancel_task(room.code)
                room.dj_key = key
                room.dj_announcement = None
                text = build_announcement_text(
                    room.phase,
                    song.title,
                    song.added_by,
                    room.score,
                    language=language,
                    style=style,
                    sequence=song.added_order,
                )
                synth_text = (
                    text
                    if device_mode
                    else build_provider_announcement_text(
                        room.phase,
                        song.title,
                        song.added_by,
                        room.score,
                        language=language,
                        style=style,
                        sequence=song.added_order,
                        provider=provider_id,
                    )
                )
                if device_mode:
                    clip_id = hashlib.sha256(
                        f"device:{key}:{text}".encode("utf-8")
                    ).hexdigest()[:32]
                    room.dj_announcement = DjAnnouncement(
                        id=clip_id,
                        phase=room.phase,
                        text=text,
                        audio_format="device",
                    )
                    room.dirty = True
                else:
                    assert synth is not None
                    task = asyncio.create_task(
                        self._generate(
                            room,
                            key,
                            text,
                            synth_text=synth_text,
                            phase=room.phase,
                            provider_id=provider_id,
                            synth=synth,
                            language=language,
                            style=style,
                            gender=gender,
                        )
                    )
                    self._tasks[room.code] = task
                    task.add_done_callback(
                        lambda done, code=room.code: self._task_done(code, done)
                    )

        if device_mode:
            return
        if not room.settings.ai_dj_enabled or synth is None or provider_id is None:
            return
        if room.phase != "PLAYBACK" or song is None:
            return
        # Only prewarm near the end of playback so skipped/stopped songs don't
        # burn TTS quota on clips that are never heard.
        remaining_ms = room.playback_duration_ms - room.playback_position_ms
        if room.playback_duration_ms <= 0 or remaining_ms > PREWARM_WINDOW_MS:
            return
        if remaining_ms < -PREWARM_WINDOW_MS:
            return
        # Pre-synthesize the upcoming song's countdown clip near the end of the
        # current song so the NEXT countdown can play immediately.
        if self._phase_allowed(room, "NEXT") and room.queue:
            upcoming = room.queue[0]
            if upcoming is not room.now_playing:
                next_style = resolve_ai_dj_style(room, "NEXT", upcoming)
                next_text = build_announcement_text(
                    "NEXT",
                    upcoming.title,
                    upcoming.added_by,
                    None,
                    language=language,
                    style=next_style,
                    sequence=upcoming.added_order,
                )
                next_synth_text = build_provider_announcement_text(
                    "NEXT",
                    upcoming.title,
                    upcoming.added_by,
                    None,
                    language=language,
                    style=next_style,
                    sequence=upcoming.added_order,
                    provider=provider_id,
                )
                self._ensure_prewarm(
                    next_text,
                    synth_text=next_synth_text,
                    phase="NEXT",
                    provider_id=provider_id,
                    synth=synth,
                    language=language,
                    style=next_style,
                    gender=gender,
                )
        # Pre-synthesize the current song's score reaction near the end.
        if self._phase_allowed(room, "SCORE") and room.planned_score is not None:
            score_style = resolve_ai_dj_style(room, "SCORE", song)
            score_text = build_announcement_text(
                "SCORE",
                song.title,
                song.added_by,
                room.planned_score,
                language=language,
                style=score_style,
                sequence=song.added_order,
            )
            score_synth_text = build_provider_announcement_text(
                "SCORE",
                song.title,
                song.added_by,
                room.planned_score,
                language=language,
                style=score_style,
                sequence=song.added_order,
                provider=provider_id,
            )
            self._ensure_prewarm(
                score_text,
                synth_text=score_synth_text,
                phase="SCORE",
                provider_id=provider_id,
                synth=synth,
                language=language,
                style=score_style,
                gender=gender,
            )

    def _ensure_prewarm(
        self,
        text: str,
        *,
        synth_text: str | None = None,
        phase: str,
        provider_id: str,
        synth: TtsSynthesizer,
        language: str,
        style: str,
        gender: str,
    ) -> None:
        clip_id = self._clip_id(
            text, phase, provider_id, synth, language, style, gender
        )
        if self.get_clip(clip_id) is not None:
            return
        if clip_id in self._prewarm_tasks or clip_id in self._prewarm_attempted:
            return
        self._prewarm_attempted[clip_id] = None
        while len(self._prewarm_attempted) > MAX_PREWARM_ATTEMPTS:
            self._prewarm_attempted.popitem(last=False)
        task = asyncio.create_task(
            self._prewarm_clip(
                clip_id,
                text,
                synth_text=synth_text,
                phase=phase,
                provider_id=provider_id,
                synth=synth,
                language=language,
                style=style,
                gender=gender,
            )
        )
        self._prewarm_tasks[clip_id] = task
        task.add_done_callback(lambda _done, cid=clip_id: self._prewarm_tasks.pop(cid, None))

    async def _prewarm_clip(
        self,
        clip_id: str,
        text: str,
        *,
        synth_text: str | None = None,
        phase: str,
        provider_id: str,
        synth: TtsSynthesizer,
        language: str,
        style: str,
        gender: str,
    ) -> None:
        try:
            if self.get_clip(clip_id) is not None:
                return
            data = await asyncio.wait_for(
                synth.synthesize(
                    synth_text or text,
                    phase=phase,
                    language=language,
                    style=style,
                    gender=gender,
                ),
                timeout=float(
                    getattr(synth, "synthesis_timeout_seconds", SYNTH_TIMEOUT_SECONDS)
                ),
            )
            if data:
                audio_format = detect_audio_format(data) or getattr(
                    synth, "default_audio_format", "wav"
                )
                self._store_clip(clip_id, data, audio_format)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            self._note_provider_error(provider_id, exc)
            logger.info("AI DJ prewarm failed (%s): %s", provider_id, exc)

    def _task_done(self, code: str, task: asyncio.Task[None]) -> None:
        if self._tasks.get(code) is task:
            self._tasks.pop(code, None)

    def _cancel_task(self, code: str) -> None:
        task = self._tasks.pop(code, None)
        if task is not None and not task.done():
            task.cancel()

    async def _generate(
        self,
        room: Any,
        key: str,
        text: str,
        *,
        synth_text: str | None = None,
        phase: str,
        provider_id: str,
        synth: TtsSynthesizer,
        language: str,
        style: str,
        gender: str,
    ) -> None:
        try:
            clip_id = self._clip_id(
                text, phase, provider_id, synth, language, style, gender
            )
            clip = self.get_clip(clip_id)
            if clip is None:
                data = await asyncio.wait_for(
                    synth.synthesize(
                        synth_text or text,
                        phase=phase,
                        language=language,
                        style=style,
                        gender=gender,
                    ),
                    timeout=float(
                        getattr(
                            synth, "synthesis_timeout_seconds", SYNTH_TIMEOUT_SECONDS
                        )
                    ),
                )
                if not data:
                    raise RuntimeError("Empty TTS clip")
                audio_format = detect_audio_format(data) or getattr(
                    synth, "default_audio_format", "wav"
                )
                self._store_clip(clip_id, data, audio_format)
                clip = self.get_clip(clip_id)
            if clip is None:
                raise RuntimeError("TTS clip was not cached")
            settings = room.settings
            if (
                room.dj_key != key
                or not settings.ai_dj_enabled
                or room.phase not in DJ_PHASES
                or getattr(room, "dj_wait_expired", False)
                or room.now_playing is None
                or settings.ai_dj_language != language
                or resolve_ai_dj_style(
                    room, room.phase, room.now_playing, settings.ai_dj_style
                )
                != style
                or settings.ai_dj_gender != gender
            ):
                return
            room.dj_announcement = DjAnnouncement(
                id=clip_id,
                phase=room.phase,
                text=text,
                audio_format=clip.format,
            )
            room.dirty = True
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            self._note_provider_error(provider_id, exc)
            logger.info("AI DJ generation failed for %s: %s", room.code, exc)
            self._notify_generation_failed(room, key)

    async def close(self) -> None:
        tasks = list(self._tasks.values()) + list(self._prewarm_tasks.values())
        self._tasks.clear()
        self._prewarm_tasks.clear()
        for task in tasks:
            if not task.done():
                task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
