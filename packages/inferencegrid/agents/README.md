# Agent engine

`catalog` and `registry` define role policy and persistent discovery. `builtins` binds typed role implementations to the restricted `evidence` tool. `delegation` mediates tasks through the `bus` transport and the versioned `context` workspace. The [demo](../../../docs/DEMO_WORKFLOW.md) uses a fixed coordinator and no scheduler.

The [protocol](../../../docs/AGENT_PROTOCOL.md) defines the local transitions and replay rules. Callers own the transaction. Keep untrusted inputs outside the host's identity and permission checks.
