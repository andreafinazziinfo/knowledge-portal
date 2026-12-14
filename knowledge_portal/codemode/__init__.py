"""Code Mode sandbox: a read-only AST interpreter plus process isolation.

Modules: ``errors``, ``limits`` (caps, env settings, rlimits), ``safe_builtins``, ``operators``, ``sdk`` and
``sdk_reference`` (the ``portal`` object), ``evaluator`` (node-type dispatch interpreter), ``inline``,
``pool`` (long-lived workers) and ``isolation`` (``execute_codemode``). ``knowledge_portal.codemode_sandbox``
is the compatibility facade.
"""
