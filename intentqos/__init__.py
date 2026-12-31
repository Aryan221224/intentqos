"""IntentQoS -- an intent-aware adaptive QoS engine for mixed home broadband traffic.

Reference implementation for the Tata Elxsi TELIPORT Season 4 case study
"Adaptive QoS Engine for Mixed Home Broadband Traffic".
"""

__version__ = "2.1.0"

# Traffic classes produced by the classifier (header-only, no payload inspection)
LABELS = ("voip", "gaming", "video", "streaming", "web", "bulk")

# Scheduling tiers ("tins"), highest priority first
TIN_INTENT, TIN_VOICE, TIN_VIDEO, TIN_BE, TIN_BULK = 0, 1, 2, 3, 4
TIN_STREAM = 5             # films and TV: their own class, so page loads and downloads cannot make them stall
TIN_L4S = 6                # flows whose sender supports L4S (ECT(1)): marked at 1 ms of queue instead of dropped at 5
TIN_NAMES = {TIN_INTENT: "intent", TIN_VOICE: "voice", TIN_VIDEO: "video", TIN_BE: "besteffort", TIN_BULK: "bulk",
             TIN_STREAM: "stream", TIN_L4S: "l4s"}

# who may use bandwidth that others leave unused, first to last (the kernel's borrowing order)
TIN_ORDER = {TIN_INTENT: 0, TIN_VOICE: 0, TIN_VIDEO: 1, TIN_BE: 2, TIN_STREAM: 3, TIN_L4S: 3, TIN_BULK: 3}

LABEL_TO_TIN = {
    "voip": TIN_VOICE,
    "gaming": TIN_VOICE,
    "video": TIN_VIDEO,
    "streaming": TIN_STREAM,   # buffered video tolerates delay but must keep the rate of its picture quality
    "web": TIN_BE,
    "bulk": TIN_BULK,
    None: TIN_BE,
}
