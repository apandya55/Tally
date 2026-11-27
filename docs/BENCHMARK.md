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

## Field benchmark

[`compare.py`](../research/handwriting/compare.py) runs every engine on the same 2,000 test fields using the app's settings. It removes non-digit characters from Tesseract and Vision output before scoring. It resamples whole writers for the intervals because fields from the same writer are related.

| | Test (held-out writers, held-out prompt slots) | Seen prompts (held-out writers, shared prompt slots) |
| --- | ---: | ---: |
| Tally | 90.0% (88.1 to 91.6) | 95.6% (94.4 to 96.5) |
| Apple Vision | 69.8% (66.9 to 72.5) | 71.9% (69.3 to 74.1) |
| Tesseract | 11.3% (9.7 to 13.0) | 12.3% (10.6 to 14.1) |

The `Test` split holds out both writer IDs and printed prompt slots (`hsf_4`, prompts 75 to 99), whereas `Seen prompts` (`hsf_7`) reuses the training prompts. Some short or common digit strings still recur across NIST prompt slots: 453 of the 2,000 sampled `Test` fields (92 distinct strings) also appear in the original training records, and training additionally generates recombined digit strings. On the 1,547 `Test` fields whose answer string was absent from the original training records, Tally read 1,387 correctly (89.7%).

## Form benchmark

[`real_ink.py`](../research/handwriting/real_ink.py) places test writers' ink on Tally's forms, one writer per page, and turns each page into a flatbed scan, a phone photo at an angle on a dark table, or a degraded 100 DPI scan. [`calibrate.py`](../research/handwriting/calibrate.py) sends the pages through the functions an upload uses.

ZIP codes and counts are strips exactly as someone wrote them. Phone numbers join two strips by one writer with a drawn dash. Dates, names, and text are composed from loose characters in the same split. Checkbox marks are drawn.

| Test, 226 writers | With Apple Vision (500 pages) | Without Apple Vision (300 pages) |
| --- | ---: | ---: |
| Number fields exact | 1,978 of 2,542 (77.8%, 74.5 to 81.1) | 1,171 of 1,533 (76.4%, 72.0 to 80.8) |
| Word fields exact | 1,391 of 2,452 (56.7%, 54.4 to 59.2) | 809 of 1,476 (54.8%, 51.8 to 57.8) |
| Boxes read correctly | 1,617 of 1,663 (97.2%) | 972 of 1,000 (97.2%) |
| Blank fields left blank | 834 of 843 (98.9%) | 486 of 491 (99.0%) |
| Pages that would not align | 20 of 500 | 14 of 300 |
| Confidence AUROC | 0.952 | 0.929 |
| Expected calibration error | 0.019 | 0.015 |
| Errors in the least-trusted third | 382 of 412 | 226 of 254 |
| Quick-check values correct | 3,875 of 3,902 (99.3%, 99.0 to 99.6) | 2,203 of 2,219 (99.3%) |
| Quick check: numbers only | 1,450 of 1,475 (98.3%) | 764 of 778 (98.2%) |
| Actions per form (15.0 before) | 8.2 | 8.6 |

With Apple Vision enabled, exact matches for number fields were 87.2% on simulated flatbed scans, 84.4% on simulated photos, and 61.4% on simulated 100 DPI scans. If a page fails alignment, every field on it counts as a miss.

The action count includes one quick check per form and one decision for each remaining field. The benchmark has no timings for human review.

Version 0.4.0 read 76.2% of the 1,066 number fields on the first 210 pages, up from 54.9% in the previous release.

## Added layouts

[`added_layouts.py`](../research/handwriting/added_layouts.py) saves the three blank forms as if someone had added them, then reads the same 500 test pages. Alignment and reading get only the blank picture and the boxes.

| Same 500 pages | Built-in path | Added-layout path |
| --- | ---: | ---: |
| Number fields exact | 1,978 of 2,542 (77.8%, 74.5 to 81.1) | 2,048 of 2,542 (80.6%, 77.5 to 83.4) |
| Word fields exact | 1,391 of 2,452 (56.7%) | 1,444 of 2,452 (58.9%) |
| Boxes read correctly | 1,617 of 1,663 (97.2%) | 1,642 of 1,663 (98.7%) |
| Blank fields left blank | 834 of 843 (98.9%) | 831 of 843 (98.6%) |
| Pages that would not align | 20 of 500 | 0 of 500 |
| Quick-check values correct, if turned on | 3,875 of 3,902 (99.3%) | 3,970 of 3,989 (99.5%) |

The added-layout path aligned all 500 pages, while fields on the 20 pages the built-in path rejected count as misses there. This test has limits of its own. The blank is the same drawing the pages were made from, the boxes were placed exactly, and the layouts are Tally's. It says how well a saved layout reads. Box suggestions were checked earlier on four synthetic forms drawn for that purpose and have not been measured on a collection of real forms; those test files were removed with the older test suite.

## Word recognition

On calibration pages with words assembled from individual characters, Tally read 57% of words exactly and Apple Vision read 50%. Since training used assembled words, the comparison also used a continuous handwritten paragraph from 100 NIST forms.

| | Character error rate | Word error rate |
| --- | ---: | ---: |
| Apple Vision | 3.8% | 12.8% |
| Tally | 16.3% | 57.4% |
| Tesseract | 24.9% | 66.3% |

Those paragraphs came from writers in the training split. Even on that set, Apple's character error rate was roughly a quarter of Tally's. The app uses Apple Vision for words when available and falls back to its bundled recognizer. Quantized TrOCR-small read 20% of assembled words on the calibration pages and is excluded from the app.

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
- **What cannot be rerun from this repository alone:** The historical box-suggestion checks mentioned above and human review timing (not yet measured).

Download `hsf_page.zip` (348 MB) and `by_field.zip` (541 MB) from [NIST](https://www.nist.gov/srd/nist-special-database-19) and unpack them into `~/.cache/tally-data/sd19_page` and `sd19_field`.

```bash
CACHE=~/.cache/tally-data
python research/handwriting/extract_nist.py --pages $CACHE/sd19_page/hsf_page --out $CACHE/fields
python research/handwriting/audit_key.py --fields $CACHE/fields --pages $CACHE/sd19_page/hsf_page
python research/handwriting/train.py --fields $CACHE/fields --chars $CACHE/sd19_field/by_field
python research/handwriting/train.py --fields $CACHE/fields --chars $CACHE/sd19_field/by_field --resume $CACHE/fields/best.pt --epochs 7 --lr 7e-4
python research/handwriting/calibrate.py fit --cache $CACHE --pages 500
make results
```

To rerun only the published evaluation tables against the bundled ONNX model and fitted confidence file without retraining, unpack the NIST archives, run `extract_nist.py` and `audit_key.py`, and run `make results` (which executes `compare.py`, `calibrate.py test`, `added_layouts.py`, and `paragraph.py`).

Stage one used 16 epochs on hsf_0 to hsf_3 before the split was fixed, so a fresh training run will differ slightly. Training takes about 90 minutes on an M5 laptop.
