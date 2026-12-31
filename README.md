# TokenWindow Diff

Find the individual prompts that stop fitting when you change tokenizers, chat templates or context windows. Run the check offline with Python 3.10+ and no runtime dependencies.

A smaller corpus total can hide a broken request. In this synthetic example, total input drops by **25 tokens** and the number of requests over budget stays at one. But the failing request has changed.

| Request | Before | After | Result with a 90-token budget |
| --- | ---: | ---: | --- |
| manual | 88 | 93 | Newly over by 3 |
| search | 96 | 79 | Recovered |
| faq | 64 | 51 | Still fits |
| **Total** | **248** | **223** | **1 new overflow** |

## Try it

From the repository root, paste this into a POSIX shell.

```sh
python tokenwindow_diff.py --window 100 --reserve 10 <<'EOF'
{"id":"manual","before":88,"after":93}
{"id":"search","before":96,"after":79}
{"id":"faq","before":64,"after":51}
EOF
```

```text
Input budget   90 -> 90
Total tokens   248 -> 223 (-25)
Requests       3
Newly over     1
Recovered      1
Still over     0
  "manual"  88 -> 93  (3 over)
```

To install the command in your current virtual environment, run `python -m pip install .` and use `tokenwindow-diff` in place of `python tokenwindow_diff.py`.

## Bring your own tokenizers

Pass two functions that count tokens for the same text. This runnable example compares a whitespace tokenizer with one that separates punctuation. Both are toy counters for demonstrating the interface.

```python
import re
from tokenwindow_diff import audit, count_texts

samples = [("greeting", "Hello, world!"), ("short", "OK")]
rows = count_texts(
    samples,
    before=lambda text: len(text.split()),
    after=lambda text: len(re.findall(r"\w+|[^\w\s]", text)),
)
report = audit(rows, window=3)
assert report.newly_over == 1
assert report.examples[0].id == "greeting"
print(report.summary())
```

For a model migration, use the actual tokenizers. For example, with two initialized tiktoken encodings, use `lambda s: len(encoding.encode_ordinary(s))` for each plain-text counter. To compare full chat requests, count the serialized prompt with each model's own chat template, system message and tool definitions. Turn off any automatic truncation and padding before counting. Otherwise an overflow can disappear before the comparison.

## Use saved counts in CI

Save one JSON object per line in a UTF-8 file. Each record must contain exactly three fields. Use a unique, nonblank string for `id` and non-negative integers for `before` and `after`. Blank lines are ignored. Counts are for the complete input before generation. The CLI reads only these counts and IDs.

```sh
python tokenwindow_diff.py counts.jsonl --window 8192 --new-window 4096 \
  --reserve 512 --examples 0 --json --fail-on-new
```

- The input budget on each side is its context size minus the shared output reserve. With the flags above the budgets are 7,680 and 3,584. Exact fits pass. Omit `--new-window` to keep the original window size.
- `newly_over` counts requests that used to fit and now exceed the budget. `recovered` counts the reverse. `still_over` means both configurations exceed their respective budgets.
- `--fail-on-new` exits with **1** for any new overflow. Existing overflows alone do not fail this check. A successful run otherwise exits with **0**. Invalid or empty input and invalid flags exit with **2**.
- Reports show the first five newly overflowing IDs by default. Use opaque IDs and `--examples 0` to keep identifiers out of shared logs. The tool processes rows in one pass and retains unique IDs to reject duplicates. The Python callbacks you supply control where raw text is processed.

## Contribute

Run `python -m unittest -v` from the project root. A useful first contribution is a reproducible adapter example for a specific tokenizer or a small test for a real migration edge case. Include synthetic inputs, the expected counts and any tokenizer version or special-token settings. Keep private prompts, user identifiers and API keys out of issues and pull requests.

## License

[MIT](LICENSE)
