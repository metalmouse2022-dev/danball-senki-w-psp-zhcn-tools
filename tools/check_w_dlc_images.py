"""Make contact sheets of DLC image payloads not found in the base game."""

from contextlib import ExitStack
from functools import lru_cache
from io import BytesIO

from PIL import Image, ImageDraw

from extract_w_text import open_loose_archive
from inventory_w_whiteblocks import decode, entries, payload, seek_starts, sha
from prepare_w_dlc_text import WORK, EXTRACT
from prepare_w_translation import read_json, write_json
from w_aif import Aif


def main():
    candidates = read_json(EXTRACT / 'new_image_candidates.json')
    work = WORK / 'image_review'
    (work / 'png').mkdir(parents=True, exist_ok=True)
    pictures = []
    errors = []

    with ExitStack() as stack:
        archives = {}
        for path in (WORK / 'ex01.cpk', WORK / 'ex02.cpk', WORK / 'overlay.bin'):
            stream = stack.enter_context(path.open('rb'))
            archives[path.stem] = open_loose_archive(stream, path)

        @lru_cache(maxsize=2)
        def member(package, ident):
            data = archives[package].extract(ident)
            return data, seek_starts(data) if data.startswith(b'SeekFile') else []

        for uid, row in enumerate(candidates):
            package, ident, *parts = row['source'].split('/')
            data, starts = member(package, ident)
            if parts[0].startswith('s'):
                start = 2048 * int(parts.pop(0)[1:])
                index = starts.index(start) + 1
                end = starts[index] if index < len(starts) else len(data)
                data = data[start:end]
            for part in parts:
                data = decode(payload(data, entries(data)[int(part)]))
            if sha(data) != row['sha256']:
                raise ValueError(f"Wrong image payload: {row['source']}")
            try:
                image = Image.open(BytesIO(data)).convert('RGBA') if data.startswith(b'\x89PNG') else Aif(data).image()
                image.save(work / 'png' / f'{uid:04d}.png')
                pictures.append(dict(row, uid=uid, width=image.width, height=image.height))
            except ValueError as exc:
                errors.append(dict(row, uid=uid, error=str(exc)))

    for page, start in enumerate(range(0, len(pictures), 30)):
        canvas = Image.new('RGB', (1350, 900), (43, 44, 47))
        draw = ImageDraw.Draw(canvas)
        for i, row in enumerate(pictures[start:start + 30]):
            image = Image.open(work / 'png' / f"{row['uid']:04d}.png").convert('RGBA')
            image.thumbnail((258, 125))
            x, y = i % 5 * 270, i // 5 * 150
            draw.text((x + 4, y + 3), f"{row['uid']:04d} {row['source']} {row['width']}x{row['height']}", fill='white')
            canvas.paste(image, (x + 4, y + 20), image)
        canvas.save(work / f'contact_{page + 1}.png')
    write_json(work / 'inventory.json', {'unique': pictures, 'errors': errors})
    print('Decoded images:', len(pictures), 'errors:', len(errors))


if __name__ == '__main__':
    main()
