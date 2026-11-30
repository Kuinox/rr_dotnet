# Conditions on indexed-history breakpoints

Set a condition or hit count on a source breakpoint or logpoint. Both are evaluated against the immutable recording, so seeking or reversing never changes which hit IDs match. Examples:

| Condition | Hit count | Matches |
|---|---|---|
| `score >= 2.5` | | Hits where the captured display text for `score` is a number at least 2.5 |
| `status == "ready"` | | Hits where `status` has exactly that text, case-sensitive |
| | `3` | Only the third recorded hit at this file and line, across all threads |
| `score != 0` | `3` | The third hit at the location **if** it has a captured numeric, nonzero `score`; not the third nonzero score |

The condition grammar is one comparison: `name operator literal`. Names match `[A-Za-z_][A-Za-z_0-9.]*` and refer to exact captured keys; a dot is part of the name, not member access. Operators: `==`, `!=`, `<`, `<=`, `>`, `>=`. A literal is either a double-quoted JSON string (with JSON escapes), or a decimal number such as `-12`, `0.125`, or `2e-3`. Numbers require a digit before the decimal point, no leading `+` or redundant leading zeroes, at least one digit after a decimal point, and at most four exponent digits. Comparison uses decimal arithmetic for numbers and ordinal Unicode code point order for strings. Numeric-looking captured text can instead be compared lexically with a quoted literal.

An absent name, or non-numeric captured text compared with a number, never matches (even for `!=`). There is no expression execution, C# evaluation, regular-expression matching, or implicit boolean conversion. Conditions are limited to 4096 characters; longer numeric captures are not parsed. Unsupported expressions and hit counts are reported as unverified breakpoints. Counts must be positive decimal integers without leading zeroes, no greater than the number of recorded hits at that location.

The breakpoint-only timeline overview counts each matching hit once even when multiple conditions/logpoints match there. The row timeline remains a view of all hits matching its own file/line/variable filters. These condition and hit-count rules apply to indexed history, not live replay.
