# How Tally was measured

The benchmarks use handwriting collected by NIST. The whole-form test places that handwriting onto Tally layouts and simulates scanning and photographing them. The raw results are in [`results/`](results/).

## Data

[NIST Special Database 19](https://www.nist.gov/srd/nist-special-database-19) has 3,669 forms, one writer each, scanned at 300 DPI. The extraction script located the digit boxes on 3,643 forms and saved 101,567 fields with answer keys.

The answer key comes from the printed prompts above the boxes. Tesseract read each prompt on up to ten copies of the form, and the majority reading became the key. Apple Vision checked the same prompts and agreed on 2,491 of 2,493. The benchmark excludes the two disagreements and takes all answers from the printed prompts.

| Split | Forms | Used for |
| --- | --- | --- |
| Train | hsf_0 to hsf_3, hsf_6, hsf_8: 2,653 writers | Recognizer weights |
| Calibration | hsf_4 with prompts 50 to 74 | Epoch selection and confidence fitting |
| Test | hsf_4 with prompts 75 to 99 | Held-out evaluation |
| Seen prompts | hsf_7: 484 writers in the sample | Secondary number only |

## Time saved

Before 0.6.0, Tally took ~30% less time than typing on 50 event sign-in sheets. Other forms and batch sizes will differ.

In a separate [automated comparison](results/workflow.json), Chromium opened the workspace on a running server, uploaded three copies of the same practice sign-in sheet, corrected readings from the answer key and downloaded Excel. All 12 rows matched in both versions. Repeating the event name cut the text replaced from 111 characters to 53. The script used 24 controls instead of 34, excluding text replacements. One run took 4.94 seconds in 0.6.0 and 9.02 seconds in 0.5.0. The script did not spend time reading handwriting or typing each character. Repeated pages favor reuse.

## Field benchmark

[`compare.py`](../research/handwriting/compare.py) runs every engine on the same 2,000 test fields using the app's settings. It removes non-digit characters from Tesseract and Vision output before scoring. It resamples whole writers for the intervals because fields from the same writer are related.

| | Test (held-out writers, held-out prompt slots) | Seen prompts (held-out writers, shared prompt slots) |
| --- | ---: | ---: |
| Tally | 91.3% (89.5 to 92.9) | 95.9% (94.6 to 96.9) |
| Apple Vision | 69.8% (66.9 to 72.5) | 71.9% (69.3 to 74.1) |
| Tesseract | 11.3% (9.7 to 13.0) | 12.3% (10.6 to 14.1) |

The `Test` split holds out both writer IDs and printed prompt slots (`hsf_4`, prompts 75 to 99), whereas `Seen prompts` (`hsf_7`) reuses the training prompts. Some short or common digit strings still recur across NIST prompt slots: 453 of the 2,000 sampled `Test` fields (92 distinct strings) also appear in the original training records, and training additionally generates recombined digit strings. On the 1,547 `Test` fields whose answer string was absent from the original training records, Tally read 1,406 correctly (90.9%).

The 0.4.0 model read 90.0% (88.1 to 91.6) of the same `Test` fields and 89.7% of the absent strings.

## Form benchmark

[`real_ink.py`](../research/handwriting/real_ink.py) places test writers' ink on Tally's forms, one writer per page, and turns each page into a flatbed scan, a phone photo at an angle on a dark table, or a degraded 100 DPI scan. [`calibrate.py`](../research/handwriting/calibrate.py) sends the pages through the functions an upload uses.

ZIP codes and counts are strips exactly as someone wrote them. Phone numbers join two strips by one writer with a drawn dash. Dates, names, and text are composed from loose characters in the same split. Checkbox marks are drawn.

| Test, 226 writers | With Apple Vision (500 pages) | Without Apple Vision (300 pages) |
| --- | ---: | ---: |
| Number fields exact | 2,231 of 2,542 (87.8%, 85.5 to 90.0) | 1,312 of 1,533 (85.6%, 82.7 to 88.3) |
| Word fields exact | 1,829 of 2,452 (74.6%, 72.3 to 76.7) | 1,032 of 1,476 (69.9%, 67.2 to 72.7) |
| Boxes read correctly | 1,643 of 1,663 (98.8%) | 995 of 1,000 (99.5%) |
| Blank fields left blank | 832 of 843 (98.7%) | 484 of 491 (98.6%) |
| Pages that would not align | 0 of 500 | 0 of 300 |
| Confidence AUROC, numbers | 0.935 | 0.933 |
| Expected calibration error, numbers | 0.011 | 0.029 |
| Number errors in the least-trusted third | 292 of 309 | 206 of 219 |
| Answers marked sure that were right | 4,349 of 4,363 (99.7%, 99.5 to 99.8) | 2,168 of 2,173 (99.8%, 99.6 to 100.0) |
| Marked sure: numbers only | 1,490 of 1,501 (99.3%) | 561 of 564 (99.5%) |
| Marked sure: words only | 387 of 388 (99.7%) | 131 of 131 (100.0%) |
| Actions per form, one answer at a time | 7.3 | 8.8 |
| Actions per form, accepting whole lines | 6.6 | 7.5 |

With Apple Vision enabled, exact matches for number fields were 93.2% on simulated flatbed scans, 93.0% on simulated photos, and 76.8% on simulated 100 DPI scans. If a page fails alignment, every field on it counts as a miss.

The run without Vision still had the macOS word list that the dictionary bonus uses. The Docker image has none, so it reads words without that bonus.

The action counts include one save per form, which approves everything marked sure. The first adds one decision for each other field. The second assumes a reviewer who fixes each wrong answer and accepts the right ones after it on a line together. Checking every field would take 15.0. The benchmark has no timings for human review.

These are estimates, not keystroke counts. They omit typing, scrolling, and extra checks for malformed numbers or lines split across a narrow screen. The 0.6.0 reader scores words separately, uses yes/no as a confidence signal and standardizes amounts such as `9mi` to `9 mi`. It also interprets some letter shapes as digits before units. Review those guesses against the original.

### Changes since 0.4.0

On the same 500 test pages, 0.4.0 read 77.8% of number fields (74.5 to 81.1) and 56.7% of word fields (54.4 to 59.2), with 20 pages that would not align. Four changes account for the difference. Each was chosen on calibration pages (`hsf_4`, prompts 50 to 74) before the test pages were read once:

| Calibration, 200 pages | Number fields | Word fields |
| --- | ---: | ---: |
| 0.4.0 through the added-layout path | 80.9% | 58.2% |
| Vision and the recognizer score each other's readings | 82.5% | 70.1% |
| Larger recognizer, plus a word-list bonus outside names | 86.3% | 73.0% |

The larger recognizer has 6.4 million parameters instead of 2 million. It was trained for 30 epochs, then 10 more at a lower learning rate, with the 0.4.0 data and splits. Its training pictures now include heavy blur, fold lines, stains, and faded contrast. These were added after the calibration pages showed hard 100 DPI scans reading at 33%, so they resemble the benchmark's own scanner simulation. Part of the 100 DPI gain may come from that match and not carry over to real scanners.

Version 0.4.0 read 76.2% of the 1,066 number fields on the first 210 pages, up from 54.9% in the previous release.

## Added layouts

Built-in layouts now read through the added-layout path, so the form benchmark above also measures it. [`added_layouts.py`](../research/handwriting/added_layouts.py) saves the three blank forms as if someone had added them and reads the same 500 test pages. Its results are identical to the table above ([`results/added-layouts.json`](results/added-layouts.json)).

This test has limits of its own. The blank is the same drawing the pages were made from, the boxes were placed exactly, and the layouts are Tally's. It says how well a saved layout reads. Box suggestions were checked earlier on four synthetic forms drawn for that purpose and have not been measured on a collection of real forms; those test files were removed with the older test suite.

## Word recognition

On calibration pages with words assembled from individual characters, Tally read 57% of words exactly and Apple Vision read 50%. Since training used assembled words, the comparison also used a continuous handwritten paragraph from 100 NIST forms.

| | Character error rate | Word error rate |
| --- | ---: | ---: |
| Apple Vision | 3.8% | 12.8% |
| Tally | 15.2% | 56.7% |
| Tesseract | 24.9% | 66.3% |

Those paragraphs came from writers in the training split. Even on that set, Apple's character error rate was roughly a quarter of Tally's. On macOS the app lets Vision propose words and the recognizer score them; without Vision the recognizer reads words alone. Quantized TrOCR-small read 20% of assembled words on the calibration pages and is excluded from the app.

## Corrections to earlier results

- An earlier version reported 90% accuracy and an AUROC of 0.86 from a simulator that received the correct answers. That run measured the scoring code.
- The first test split included new writers who had copied the same prompts as the training writers. Accuracy fell from 95% to 90% when the test moved to the held-out prompt slots in `hsf_4`.
- Tesseract read `77` as `17` in two printed prompts. Removing those prompts raised the share of calibration number readings that qualified for quick check at 99% precision from 30% to 62%.
- The previous confidence score put about one-third of errors in its lowest-scoring third, the same share as random selection would on average.

## Limits

- NIST writers printed carefully in boxes, and the test half were high-school students. Real forms may be messier. Cursive is untested for numbers.
- The scans and photos are simulated. Nobody has printed, filled, and scanned a batch of Tally forms for measurement.
- The stage-one model was scored on the test split in aggregate before fine-tuning. Prompt overlap prompted the fine-tuning, and the calibration split determined the epoch. The form benchmark ran again after the checkbox outline rule was developed on calibration pages. Number results stayed the same.
- These benchmarks measure recognition accuracy. A timing study would need reviewers to process comparable batches by hand and in Tally, then check both spreadsheets against an answer key.

## Reproduce it

### Prerequisites

- **Evaluation and calibration (`make results`, `calibrate.py`):** Install the benchmark dependencies with `pip install -r requirements-dev.txt`. Apple Vision comparisons require macOS with the helper built by `./dev.sh`.
- **Model training (`train.py`):** Requires the separate training dependencies (`pip install -r research/handwriting/requirements.txt`) plus English word and proper-name lists at `/usr/share/dict/words` and `/usr/share/dict/propernames` (present by default on macOS; on Linux, install a system dictionary package or provide those two files).
- **What cannot be rerun from this repository alone:** The historical box-suggestion checks mentioned above and the [time comparison](#time-saved).

Download `hsf_page.zip` (348 MB) and `by_field.zip` (541 MB) from [NIST](https://www.nist.gov/srd/nist-special-database-19) and unpack them into `~/.cache/tally-data/sd19_page` and `sd19_field`.

```bash
CACHE=~/.cache/tally-data
python research/handwriting/extract_nist.py --pages $CACHE/sd19_page/hsf_page --out $CACHE/fields
python research/handwriting/audit_key.py --fields $CACHE/fields --pages $CACHE/sd19_page/hsf_page
python research/handwriting/train.py --fields $CACHE/fields --chars $CACHE/sd19_field/by_field --wide 1.5 --blocks 6 --epochs 30 --save $CACHE/run1 --out $CACHE/run1
python research/handwriting/train.py --fields $CACHE/fields --chars $CACHE/sd19_field/by_field --wide 1.5 --blocks 6 --epochs 10 --lr 3e-4 --resume $CACHE/run1/best.pt --save $CACHE/run2
python tools/make_reader_blanks.py
python research/handwriting/calibrate.py fit --cache $CACHE --pages 500
make results
```

To rerun only the published evaluation tables against the bundled ONNX model and fitted confidence file without retraining, unpack the NIST archives, run `extract_nist.py` and `audit_key.py`, and run `make results` (which executes `compare.py`, `calibrate.py test`, `added_layouts.py`, and `paragraph.py`).

The second training command writes `eval/models/handwriting.onnx`. Training takes about 3.5 hours on an M5 laptop, and a fresh run will differ slightly. Without `--wide` and `--blocks`, `train.py` builds the 0.4.0 model.
