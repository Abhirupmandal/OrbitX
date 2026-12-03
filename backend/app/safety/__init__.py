"""Safety subsystem: permissions, deterministic policies, verification, gate.

See ``docs/SAFETY.md``. Nothing that changes spacecraft state may bypass this
package. The gate fails closed: any error, missing dependency, or unknown input
results in rejection, never in execution.
"""
