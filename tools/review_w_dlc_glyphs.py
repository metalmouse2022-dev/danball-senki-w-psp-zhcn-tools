"""Recover DLC-only bitmap readings with matching OCR and context evidence."""

from collections import Counter, defaultdict

import cv2
import numpy as np

from prepare_w_dlc_text import WORK, EXTRACT, DLC_TEXT
from prepare_w_translation import read_json, read_lines, write_json
from probe_w_glyph_ocr import Recognizer, draw_line, global_bank, message_lines, scan_contexts


def main():
    rows = {r['source']: r for r in read_lines(EXTRACT / 'resources.jsonl') if r.get('rows')}
    bank = read_json(EXTRACT / 'glyph_bitmaps.json')
    pixels = {k: np.frombuffer(bytes.fromhex(b['alpha']), np.uint8).reshape(b['height'], b['width'])
              for k,b in bank.items()}
    _, lines, counts = message_lines(rows, pixels, global_bank(), DLC_TEXT / 'occurrences.jsonl', use_16=True)
    wanted = sorted(counts, key=lambda k: (-counts[k], k))
    model = Recognizer()
    votes, stats = scan_contexts(model, lines, counts)
    isolated = defaultdict(Counter)
    for start in range(0, len(wanted), 24):
        keys = wanted[start:start + 24]
        for interpolation in (cv2.INTER_CUBIC, cv2.INTER_NEAREST):
            images = []
            for key in keys:
                image = draw_line([(key, None, None, pixels[key])])
                if interpolation == cv2.INTER_CUBIC:
                    image = cv2.resize(image, (40, 48), interpolation=interpolation)
                images.append(image)
            for key, result in zip(keys, model.read(images)):
                if len(result) == 1 and result[0][1] >= 0.75 and len(result[0][0]) == 1:
                    isolated[key][result[0][0]] += 1
    accepted = {}
    notes = []
    for key in wanted:
        line_votes = votes.get(key, {})
        choices = {ch for ch, records in line_votes.items() if max(r['score'] for r in records) >= 0.85}
        if len(choices) == 1:
            ch = next(iter(choices))
            if len({r['line'] for r in line_votes[ch] if r['score'] >= 0.9}) >= 2 or isolated[key][ch] >= 1:
                accepted[key] = ch
        if key not in accepted:
            notes.append({'key': key, 'occurrences': counts[key], 'isolated': dict(isolated[key]), 'context': line_votes})
    path = DLC_TEXT / 'glyph_review.json'
    if path.exists():
        accepted.update(read_json(path))
    write_json(path, accepted)
    write_json(WORK / 'glyph_context_review.json', notes)
    print({'recognized': len(accepted), 'unresolved': len(notes), **stats})


if __name__ == '__main__':
    main()
