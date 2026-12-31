# IntentQoS and the operators' standard (USP, TR-369)

`check.py` runs obuspa, the Broadband Forum's reference USP agent (prplWare and RDK-B build it in), registers a running
engine with it over the UNIX socket and then works the engine from the operator's side, through the agent: read, search,
change a setting, start and end a boost, hear about a repair.

```
git clone https://github.com/BroadbandForum/obuspa && cd obuspa && autoreconf -fi && ./configure && make
python3 systemsim/usp/check.py /path/to/obuspa          # exit status 1 when anything fails
```

The engine is the real one on a pretend kernel (`tests/engine_harness.py`), so no root is needed. This shows that both
sides understand each other; it is not a certification, and it has not run on a gateway with RDK-B.
