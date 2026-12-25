"""Generate local OCR evidence for unread W glyphs without changing the text ledger."""
from collections import Counter, defaultdict
import re
import unicodedata

import cv2
import numpy as np
import onnxruntime as ort

from prepare_w_translation import OUT, ROOT, read_json, read_lines, write_json
from rmd import decode_message
from w_font import FontTexture, Rmd, glyphs


WORK = ROOT / 'work/full_glyph_review'
MODEL = WORK / 'paddle'
UNIT = re.compile(r'\{G:[^}]+\}|\[(?:n|p|ctl[0-9]+:[a-f0-9]*)\]|.', re.DOTALL)


class Recognizer:
    def __init__(self):
        options = ort.SessionOptions()
        options.intra_op_num_threads = 4
        options.log_severity_level = 3
        self.session = ort.InferenceSession(str(MODEL / 'PP-OCRv5_mobile_rec.onnx'),
                                            sess_options=options, providers=['CPUExecutionProvider'])
        self.characters = [''] + read_json(MODEL / 'PP-OCRv5_mobile_rec.dict.json') + [' ']
        self.input_name = self.session.get_inputs()[0].name

    def read(self, images):
        width = max(img.shape[1] for img in images)
        data = np.zeros((len(images), 3, 48, width), np.float32)
        for i, img in enumerate(images):
            data[i, :, :, :img.shape[1]] = img.astype(np.float32) / 127.5 - 1
        scores = self.session.run(None, {self.input_name: data})[0]
        if scores.shape[2] != len(self.characters):
            raise ValueError('model vocabulary does not match its output')
        labels = scores.argmax(2)
        confidence = scores.max(2)
        for indices, probs in zip(labels, confidence):
            sequence = []
            last = 0
            for index, probability in zip(indices, probs):
                if index and index != last:
                    sequence.append((self.characters[index], float(probability)))
                last = index
            yield sequence


def resize_ink(bitmap, height, interpolation):
    width = max(1, round(bitmap.shape[1] * height / bitmap.shape[0]))
    return cv2.resize(bitmap, (width, height), interpolation=interpolation)


def pixel_bank():
    bank = read_json(OUT / 'glyph_bitmaps.json')
    return {key: np.frombuffer(bytes.fromhex(row['alpha']), np.uint8).reshape(row['height'], row['width'])
            for key, row in bank.items()}


def global_bank():
    source = ROOT / 'work/font_probe_v001'
    result = {}
    for cell, index in [(14, 7), (10, 13)]:
        stem = f'main_1000_{index}'
        font = Rmd((source / (stem + '.rmd')).read_bytes())
        texture = FontTexture((source / (stem + '.rmdt')).read_bytes())
        result[cell] = [np.asarray(r['bitmap']) for r in glyphs(font, texture)]
    return result


def message_lines(records, pixels, globals_by_cell, occurrences=OUT / 'occurrences.jsonl', *, use_16=False):
    labels = defaultdict(set)
    samples = []
    row_counts = Counter()
    seen_lines = set()
    for row in read_lines(occurrences):
        if row['cell'] == 16 and not use_16:
            continue
        rec = records[row['source']]
        glyph_keys = rec.get('glyph_keys', {})
        codes = []
        for token in decode_message(bytes.fromhex(row['raw_hex'])):
            if token[0] == 'g':
                codes.append(token[1])
            elif token[1] not in (16, 17):
                codes.append(0)
        units = UNIT.findall(row['ja'])
        if len(codes) != len(units):
            continue
        line = []
        for code, char in zip(codes + [0], units + ['[n]']):
            if not code:
                if char in ('[n]', '[p]') and line:
                    key = tuple((item[0], item[2]) for item in line)
                    unknown = [item[0] for item in line if item[1].startswith('{G:')]
                    anchors = sum(not item[1].startswith('{G:') and item[1].strip() != '' for item in line)
                    if unknown and anchors >= 3 and 4 <= len(line) <= 48 and key not in seen_lines:
                        seen_lines.add(key)
                        samples.append((row['id'], line, tuple(set(unknown))))
                        row_counts.update(unknown)
                    line = []
                continue
            if code <= 297:
                origin = row['cell'] if row['cell'] in globals_by_cell else 14
                bitmap = globals_by_cell[origin][code - 1]
                line.append((f'g{code}', char, origin, bitmap))
            else:
                key = glyph_keys.get(str(code - 301))
                if key not in pixels:
                    line = []
                    continue
                if not char.startswith('{G:'):
                    labels[key].add(char)
                line.append((key, char, row['cell'], pixels[key]))
    return {k: next(iter(v)) for k, v in labels.items() if len(v) == 1}, samples, row_counts


def draw_line(line):
    tiles = [resize_ink(bitmap, 40, cv2.INTER_NEAREST) for _, _, _, bitmap in line]
    image = np.full((48, 8 + sum(tile.shape[1] for tile in tiles)), 255, np.uint8)
    x = 4
    for tile in tiles:
        image[4:44, x:x + tile.shape[1]] -= tile
        x += tile.shape[1]
    return image


def equivalent(char):
    return unicodedata.normalize('NFKC', char).replace('〜', '~').replace('’', "'")


def scan_contexts(model, samples, counts):
    # Try several distinct lines per point pattern. Avoid spending OCR work on duplicated text.
    samples = sorted(samples, key=lambda r: (len(r[2]), -sum(1 / counts[k] for k in r[2]), len(r[1]), r[0]))
    picked = []
    visits = Counter()
    for identity, line, unknown in samples:
        if any(visits[k] < 8 for k in unknown):
            visits.update(unknown)
            image = draw_line(line)
            picked.append((image, identity, line))
    picked.sort(key=lambda x: x[0].shape[1])
    votes = defaultdict(lambda: defaultdict(list))
    exact = 0
    for start in range(0, len(picked), 4):
        group = picked[start:start + 4]
        for (_, identity, original), read in zip(group, model.read([x[0] for x in group])):
            actual = [(ch, prob) for ch, prob in read if ch.strip()]
            expected = [x for x in original if x[1].strip()]
            if len(actual) != len(expected) or any(len(ch) != 1 for ch, _ in actual):
                continue
            if any(not token[1].startswith('{G:') and equivalent(token[1]) != equivalent(ch)
                   for token, (ch, _) in zip(expected, actual)):
                continue
            exact += 1
            for token, (ch, prob) in zip(expected, actual):
                if token[1].startswith('{G:'):
                    votes[token[0]][ch].append({'id': identity, 'score': round(prob, 4),
                                                'line': ''.join(x[0] for x in actual)})
        if start and start % 600 == 0:
            print(f'line OCR {start}/{len(picked)}; aligned {exact}', flush=True)
    return {key: dict(value) for key, value in votes.items()}, {'tested': len(picked), 'aligned': exact}


def main():
    records = {r['source']: r for r in read_lines(OUT / 'resources.jsonl')}
    pixels = pixel_bank()
    model = Recognizer()
    known, lines, counts = message_lines(records, pixels, global_bank())
    keys = sorted(pixels)
    results = {}
    for interpolation in (cv2.INTER_NEAREST, cv2.INTER_LINEAR):
        field = 'nearest' if interpolation == cv2.INTER_NEAREST else 'linear'
        for start in range(0, len(keys), 64):
            group = keys[start:start + 64]
            images = []
            for key in group:
                img = np.full((48, 56), 255, np.uint8)
                tile = resize_ink(pixels[key], 38, interpolation)
                if tile.shape[1] > 56:
                    raise ValueError(f'glyph does not fit OCR tile: {key}')
                left = (56 - tile.shape[1]) // 2
                img[5:43, left:left + tile.shape[1]] -= tile
                images.append(img)
            for key, raw in zip(group, model.read(images)):
                results.setdefault(key, {})[field] = raw
        print(f'isolated OCR {field} completed', flush=True)
    report = {'known_labels': known, 'isolated': results}
    write_json(WORK / 'ocr_isolated.json', report)
    votes, stats = scan_contexts(model, lines, counts)
    write_json(WORK / 'ocr_context.json', {'statistics': stats, 'votes': votes})
    print(stats, flush=True)


if __name__ == '__main__':
    main()
