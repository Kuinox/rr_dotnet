# Numeric observations across indexed history: `rr/series`

Use this read-only DAP request for a variable plot. Unlike `rr/timeline`, it aggregates **all** matching hits in the requested interval, independent of the current page or debugger position. The x-axis is ordered **hit ID**, not wall time, elapsed duration or rr event number.

| Argument | Meaning |
|---|---|
| `variable` | Required exact captured name, case-sensitive. Not an expression. |
| `file`, `line` | Optional exact recorded path and/or 1-based source line. These filter samples, not the axis. |
| `firstId`, `lastId` | Optional inclusive endpoints; default to the first and last hit of the entire index. An endpoint outside the index or a reversed range is an error. |
| `buckets` | Integer 1–512, default 100. If the range is shorter, returns one bin per ID. |

For example, `{"variable":"score","firstId":1,"lastId":6,"buckets":2}` might return:

```json
{
  "variable":"score", "firstId":1, "lastId":6, "currentId":4,
  "buckets":[
    {"firstId":1,"lastId":3,"count":2,"nonNumericCount":0,
     "firstHitId":1,"lastHitId":3,"firstValue":"2.50","lastValue":"-1",
     "min":"-1","max":"2.50"},
    {"firstId":4,"lastId":6,"count":0,"nonNumericCount":1,
     "firstHitId":null,"lastHitId":null,"firstValue":null,"lastValue":null,
     "min":null,"max":null}
  ]
}
```

Bins partition the inclusive ID range with no overlaps or omitted intervals; `firstHitId` and `lastHitId` identify actual numeric observations, not the bin edges. `count` is the number of numeric observations. `nonNumericCount` counts captures of this key that failed numeric parsing. A hit where the key is absent contributes to neither count. Thread, method or shadowed-local identity is not inferred; matching occurrences of the name across threads and scopes are aggregated together. Use file/line filters to narrow the source location.

Captured values are display strings, not type metadata. The accepted format is an optional minus sign, decimal integer without redundant leading zeroes, optional fractional part with digits, and optional `e`/`E` exponent with optional sign and 1–4 digits. Strings with whitespace, `NaN`, infinities, placeholders, and values longer than 4096 characters are nonnumeric. Extrema are compared in exact decimal arithmetic. All four value fields are **strings** (or `null`), preserving precision beyond a JSON double. The extrema's spelling can differ from the captured spelling (e.g. `1e20` versus `1E+20`).

**Rendering:** Show bin ranges and observed samples; leave empty bins empty. Do not join across gaps or assume the value persisted between hits, even within a populated bin. When a renderer cannot represent a finite decimal, report that limitation rather than plotting zero or infinity. Seeking is a separate `rr/seek {id}` request and should target an observed hit, not a bucket boundary.

The adapter streams matching records, retains at most 512 bins and a one-entry query cache, and does not modify the index or move the cursor. A first full-range request for a frequently captured variable can take time proportional to the matching captures; repeat requests after a seek reuse the bins and return the new `currentId`.
