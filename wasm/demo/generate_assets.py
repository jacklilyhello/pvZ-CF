#!/usr/bin/env python3
"""Generate the original greenhouse preview assets for the hosted web build."""

import argparse
import json
import math
from pathlib import Path
import struct
import wave
import zlib
from xml.etree import ElementTree


def ink(value, alpha=255):
    return bytes((*bytes.fromhex(value), alpha))


def png_chunk(kind, data):
    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))


class Surface:
    def __init__(self, width, height, scale=2):
        self.width = width
        self.height = height
        self.scale = scale
        self.row_pixels = width * scale
        self.pixels = bytearray(self.row_pixels * height * scale * 4)

    def span(self, left, right, y, color):
        left = max(0, left)
        right = min(self.row_pixels, right)
        if right > left:
            start = 4 * (y * self.row_pixels + left)
            self.pixels[start:start + 4 * (right - left)] = color * (right - left)

    def rect(self, x, y, width, height, color):
        scale = self.scale
        top = max(0, round(y * scale))
        bottom = min(self.height * scale, round((y + height) * scale))
        for line in range(top, bottom):
            self.span(round(x * scale), round((x + width) * scale), line, color)

    def polygon(self, points, color):
        points = [(x * self.scale, y * self.scale) for x, y in points]
        edges = list(zip(points, points[1:] + points[:1]))
        top = max(0, math.floor(min(y for _, y in points)))
        bottom = min(self.height * self.scale, math.ceil(max(y for _, y in points)))
        for line in range(top, bottom):
            y = line + .5
            cuts = sorted(
                x1 + (x2 - x1) * (y - y1) / (y2 - y1)
                for (x1, y1), (x2, y2) in edges
                if min(y1, y2) <= y < max(y1, y2)
            )
            for left, right in zip(cuts[::2], cuts[1::2]):
                self.span(math.ceil(left - .5), math.ceil(right - .5), line, color)

    def ellipse(self, x, y, radius_x, radius_y, color):
        self.polygon([
            (x + radius_x * math.cos(angle), y + radius_y * math.sin(angle))
            for angle in (i * math.tau / 36 for i in range(36))
        ], color)

    def line(self, x1, y1, x2, y2, width, color):
        length = math.hypot(x2 - x1, y2 - y1)
        dx = (y2 - y1) * width / (2 * length)
        dy = (x2 - x1) * width / (2 * length)
        self.polygon([(x1 - dx, y1 + dy), (x1 + dx, y1 - dy),
                      (x2 + dx, y2 - dy), (x2 - dx, y2 + dy)], color)

    def save_png(self, path):
        if self.scale == 1:
            pixels = self.pixels
        else:
            pixels = bytearray(self.width * self.height * 4)
            out = 0
            row_bytes = self.row_pixels * 4
            for y in range(self.height):
                start = y * self.scale * row_bytes
                for x in range(self.width):
                    origin = start + x * self.scale * 4
                    indices = (origin, origin + 4, origin + row_bytes, origin + row_bytes + 4)
                    alpha = sum(self.pixels[index + 3] for index in indices)
                    if alpha:
                        for channel in range(3):
                            pixels[out + channel] = sum(
                                self.pixels[index + channel] * self.pixels[index + 3]
                                for index in indices
                            ) // alpha
                        pixels[out + 3] = alpha // 4
                    out += 4
        stride = self.width * 4
        scanlines = b''.join(b'\0' + pixels[i:i + stride] for i in range(0, len(pixels), stride))
        header = struct.pack('>IIBBBBB', self.width, self.height, 8, 6, 0, 0, 0)
        path.write_bytes(b'\x89PNG\r\n\x1a\n' + png_chunk(b'IHDR', header)
                         + png_chunk(b'IDAT', zlib.compress(scanlines, 9)) + png_chunk(b'IEND', b''))


GLYPHS = {
    '!': (4, 4, 4, 4, 4, 0, 4), '(': (2, 4, 8, 8, 8, 4, 2), ')': (8, 4, 2, 2, 2, 4, 8),
    '+': (0, 4, 4, 31, 4, 4, 0), '-': (0, 0, 0, 31, 0, 0, 0), '.': (0, 0, 0, 0, 0, 0, 4),
    '/': (1, 1, 2, 4, 8, 16, 16), ':': (0, 0, 4, 0, 0, 4, 0), '?': (14, 17, 1, 2, 4, 0, 4),
    '0': (14, 17, 19, 21, 25, 17, 14), '1': (4, 12, 4, 4, 4, 4, 14), '2': (14, 17, 1, 6, 8, 16, 31),
    '3': (30, 1, 1, 14, 1, 1, 30), '4': (2, 6, 10, 18, 31, 2, 2), '5': (31, 16, 16, 30, 1, 1, 30),
    '6': (14, 16, 16, 30, 17, 17, 14), '7': (31, 1, 2, 4, 8, 8, 8), '8': (14, 17, 17, 14, 17, 17, 14),
    '9': (14, 17, 17, 15, 1, 1, 14), 'A': (14, 17, 17, 31, 17, 17, 17), 'B': (30, 17, 17, 30, 17, 17, 30),
    'C': (14, 17, 16, 16, 16, 17, 14), 'D': (30, 17, 17, 17, 17, 17, 30), 'E': (31, 16, 16, 30, 16, 16, 31),
    'F': (31, 16, 16, 30, 16, 16, 16), 'G': (14, 17, 16, 23, 17, 17, 15), 'H': (17, 17, 17, 31, 17, 17, 17),
    'I': (14, 4, 4, 4, 4, 4, 14), 'J': (7, 2, 2, 2, 18, 18, 12), 'K': (17, 18, 20, 24, 20, 18, 17),
    'L': (16, 16, 16, 16, 16, 16, 31), 'M': (17, 27, 21, 21, 17, 17, 17), 'N': (17, 25, 21, 19, 17, 17, 17),
    'O': (14, 17, 17, 17, 17, 17, 14), 'P': (30, 17, 17, 30, 16, 16, 16), 'Q': (14, 17, 17, 17, 21, 18, 13),
    'R': (30, 17, 17, 30, 20, 18, 17), 'S': (15, 16, 16, 14, 1, 1, 30), 'T': (31, 4, 4, 4, 4, 4, 4),
    'U': (17, 17, 17, 17, 17, 17, 14), 'V': (17, 17, 17, 17, 17, 10, 4), 'W': (17, 17, 17, 21, 21, 21, 10),
    'X': (17, 17, 10, 4, 10, 17, 17), 'Y': (17, 17, 10, 4, 4, 4, 4), 'Z': (31, 1, 2, 4, 8, 16, 31),
}


def font_atlas():
    atlas = Surface(16 * 12, 6 * 16, scale=1)
    for character in range(33, 127):
        column, row = (character - 32) % 16, (character - 32) // 16
        glyph = GLYPHS.get(chr(character).upper(), GLYPHS['?'])
        for y, bits in enumerate(glyph):
            for x in range(5):
                if bits & (16 >> x):
                    atlas.rect(column * 12 + 2 * x, row * 16 + 2 * y, 2, 2, ink('ffffff'))
    return atlas


def letters(target, text, x, y, size, color):
    for index, character in enumerate(text):
        for row, bits in enumerate(GLYPHS[character]):
            for column in range(5):
                if bits & (16 >> column):
                    target.rect(x + (index * 6 + column) * size, y + row * size, size, size, color)


def field():
    art = Surface(800, 600, scale=1)
    art.rect(0, 0, 800, 600, ink('102b31'))
    art.polygon([(0, 0), (800, 0), (800, 153), (565, 157), (0, 130)], ink('32616a'))
    art.polygon([(0, 106), (122, 58), (182, 110), (319, 76), (450, 111), (541, 82),
                 (672, 115), (760, 81), (800, 105), (800, 159), (0, 159)], ink('264e56'))

    # The roof and windows stay subdued behind the status text.
    art.line(0, 119, 800, 141, 11, ink('172f37'))
    art.line(0, 126, 800, 148, 2, ink('4d7780'))
    for start, end in ((89, 44), (235, 194), (377, 350), (524, 510), (675, 668), (798, 792)):
        art.line(start, 0, end, 148, 6, ink('172f37'))
        art.line(start + 5, 0, end + 5, 148, 1, ink('507680'))

    art.polygon([(24, 153), (800, 153), (800, 519), (24, 519)], ink('273c3f'))
    art.polygon([(32, 162), (800, 162), (800, 495), (32, 495)], ink('3c5150'))
    art.rect(31, 162, 769, 3, ink('667975'))
    art.rect(26, 503, 774, 19, ink('1b343c'))
    art.rect(26, 503, 774, 2, ink('6c8983'))

    for lane in range(3):
        y = 180 + lane * 100
        art.rect(42, y + 9, 481, 91, ink('1e3231'))
        art.rect(40, y + 6, 481, 82, ink('466a4c'))
        art.rect(41, y + 8, 478, 2, ink('749168'))
        art.rect(41, y + 88, 479, 7, ink('2d4539'))
        for cell in range(6):
            x = 40 + cell * 80
            tint = ('3b624d', '3e6950')[(cell + lane) % 2]
            art.rect(x + 3, y + 12, 74, 73, ink(tint))
            for mark in range(7):
                dx = 9 + (cell * 23 + mark * 19) % 65
                dy = 18 + (lane * 11 + mark * 17) % 62
                art.line(x + dx, y + dy, x + dx + 3, y + dy - 3, 1, ink('527454'))
            art.rect(x + 5, y + 87, 70, 1, ink('657c53'))
        for x in range(552, 799, 61):
            art.rect(x, y + 87, 33, 3, ink('5e6f6a'))
        art.rect(539, y + 9, 261, 2, ink('566860'))
        art.rect(774, y + 17, 11, 62, ink('243a3d'))
        for stripe in range(5):
            art.rect(776, y + 23 + stripe * 9, 7, 2, ink('8c6d4d'))

    # Raised rails frame the terraces without resembling the game's original lawn.
    art.rect(22, 169, 11, 339, ink('12282c'))
    art.rect(25, 169, 5, 325, ink('93754e'))
    art.rect(524, 171, 4, 321, ink('6a8e81'))
    art.rect(532, 171, 4, 321, ink('27383a'))
    art.rect(790, 171, 10, 329, ink('1d3135'))
    art.rect(795, 171, 2, 329, ink('7e886d'))

    art.polygon([(0, 539), (183, 518), (480, 530), (800, 509), (800, 600), (0, 600)], ink('16343b'))
    art.line(0, 541, 800, 527, 1, ink('42646b'))
    art.line(0, 588, 800, 566, 2, ink('1d454b'))
    return art


def tower():
    art = Surface(4 * 72, 80)
    for frame, lift in enumerate((0, 2, 3, 1)):
        x = frame * 72
        art.ellipse(x + 36, 70, 28, 6, ink('10252a', 145))
        art.polygon([(x + 17, 55), (x + 52, 55), (x + 50, 67), (x + 46, 73),
                     (x + 24, 73), (x + 19, 66)], ink('162f36'))
        art.polygon([(x + 20, 56), (x + 50, 56), (x + 47, 68), (x + 24, 68)], ink('c06b50'))
        art.rect(x + 19, 54, 33, 4, ink('f19e66'))
        art.line(x + 34, 56, x + 37, 32 - lift, 8, ink('287e69'))
        art.line(x + 34, 53, x + 37, 34 - lift, 2, ink('72c589'))
        art.polygon([(x + 33, 51), (x + 20, 49), (x + 9, 34), (x + 22, 36),
                     (x + 29, 42)], ink('409b79'))
        art.polygon([(x + 37, 52), (x + 46, 41), (x + 58, 36), (x + 56, 44),
                     (x + 48, 50)], ink('62be88'))
        art.line(x + 18, 41, x + 32, 49, 1.4, ink('92d7a2'))

        # An asymmetrical bloom holds the relay lens, facing to the right.
        art.polygon([(x + 22, 26 - lift), (x + 25, 17 - lift), (x + 37, 11 - lift),
                     (x + 49, 15 - lift), (x + 55, 23 - lift), (x + 51, 35 - lift),
                     (x + 42, 40 - lift), (x + 29, 37 - lift)], ink('1d554e'))
        art.polygon([(x + 24, 26 - lift), (x + 31, 16 - lift), (x + 38, 15 - lift),
                     (x + 52, 22 - lift), (x + 47, 32 - lift), (x + 33, 35 - lift)], ink('73d8af'))
        art.polygon([(x + 37, 18 - lift), (x + 51, 20 - lift), (x + 58, 24 - lift),
                     (x + 53, 30 - lift), (x + 40, 31 - lift)], ink('2f8b76'))
        art.ellipse(x + 53, 25 - lift, 6, 6, ink('263e36'))
        art.ellipse(x + 54, 25 - lift, 3.5, 4, ink('ffd381'))
        art.ellipse(x + 55, 24 - lift, 1.5, 1.7, ink('fff1b2'))
        art.ellipse(x + 33, 22 - lift, 2, 2, ink('c1f3bb'))
    return art


def salvager():
    art = Surface(4 * 88, 80)
    for frame, lift in enumerate((0, 2, 1, 2)):
        x = frame * 88
        y = -lift
        art.ellipse(x + 43, 71, 31, 6, ink('12272d', 150))
        for leg in range(3):
            foot_x = x + 22 + 18 * leg
            step = (0, 4, 0, -4)[(frame + leg * 2) % 4]
            art.line(foot_x + 2, 54 + y, foot_x + step, 67, 5, ink('182f35'))
            art.rect(foot_x - 5 + step, 66, 12, 4, ink('5c7070'))
            art.rect(foot_x - 5 + step, 69, 12, 3, ink('263c3e'))

        art.polygon([(x + 16, 32 + y), (x + 27, 20 + y), (x + 61, 20 + y),
                     (x + 73, 30 + y), (x + 73, 51 + y), (x + 63, 59 + y),
                     (x + 23, 59 + y), (x + 13, 47 + y)], ink('1c353b'))
        art.polygon([(x + 20, 33 + y), (x + 29, 23 + y), (x + 57, 23 + y),
                     (x + 65, 30 + y), (x + 61, 50 + y), (x + 26, 52 + y),
                     (x + 18, 43 + y)], ink('d27655'))
        art.polygon([(x + 28, 25 + y), (x + 54, 25 + y), (x + 62, 29 + y),
                     (x + 43, 34 + y), (x + 20, 34 + y)], ink('eea86c'))
        art.polygon([(x + 18, 35 + y), (x + 42, 35 + y), (x + 44, 40 + y),
                     (x + 39, 46 + y), (x + 19, 44 + y)], ink('263d45'))
        art.rect(x + 22, 38 + y, 10, 3, ink('f8da84'))
        art.rect(x + 34, 39 + y, 5, 2, ink('f8da84'))
        art.line(x + 65, 33 + y, x + 71, 34 + y, 3, ink('83aa97'))
        art.line(x + 54, 23 + y, x + 57, 10 + y, 2, ink('627d76'))
        art.ellipse(x + 57, 9 + y, 3, 2, ink('f1b876'))
        art.rect(x + 46, 50 + y, 10, 3, ink('ef9d65'))
    return art


def pulse():
    art = Surface(30, 20)
    art.polygon([(0, 10), (16, 3), (27, 5), (30, 10), (27, 15), (16, 17)], ink('dfad55', 100))
    art.polygon([(6, 10), (17, 5), (26, 6), (29, 10), (26, 14), (17, 15)], ink('f1b859'))
    art.polygon([(15, 10), (22, 6), (27, 8), (27, 12), (22, 14)], ink('fff1a1'))
    return art


def logo():
    art = Surface(180, 62)
    art.polygon([(0, 12), (10, 0), (170, 0), (180, 10), (180, 52), (170, 62), (0, 62)], ink('162f37'))
    art.line(10, 1, 169, 1, 1, ink('92ba9e'))
    art.line(3, 60, 166, 60, 1, ink('527875'))
    art.polygon([(12, 29), (24, 15), (42, 15), (55, 29), (55, 50), (12, 50)], ink('3d766e'))
    art.polygon([(16, 30), (25, 19), (41, 19), (51, 30), (51, 46), (16, 46)], ink('1f473f'))
    art.line(34, 45, 33, 34, 2, ink('a9dea6'))
    art.polygon([(34, 40), (23, 36), (22, 30), (30, 31)], ink('87c995'))
    art.polygon([(34, 37), (37, 30), (45, 24), (45, 31), (40, 37)], ink('bfecac'))
    letters(art, 'GLASSHOUSE', 60, 16, 2, ink('d8eaca'))
    letters(art, 'RELAY', 60, 38, 2, ink('e9b77a'))
    return art


def save_effect(output, duration, pitch, sweep, overtone):
    rate = 22050
    frames = bytearray()
    for frame in range(round(rate * duration)):
        time = frame / rate
        envelope = min(time / .008, 1) * math.exp(-time * 24) * (1 - time / duration)
        phase = math.tau * (time * pitch + .5 * sweep * time * time)
        sample = .73 * math.sin(phase) + .27 * math.sin(overtone * phase)
        frames.extend(struct.pack('<h', round(12600 * envelope * sample)))
    with wave.open(str(output), 'wb') as audio:
        audio.setparams((1, 2, rate, 0, 'NONE', 'not compressed'))
        audio.writeframes(frames)


def generate(destination):
    destination.mkdir(parents=True, exist_ok=True)
    graphics = (
        ('field', field, 1), ('tower', tower, 4), ('salvager', salvager, 4),
        ('pulse', pulse, 1), ('logo', logo, 1), ('font', font_atlas, 1),
    )
    effects = (
        ('plant', .27, 455, 1100, 2), ('shoot', .16, 760, -2300, 1.5),
        ('hit', .19, 200, -540, 2.6),
    )

    root = ElementTree.Element('ResourceManifest')
    trial = ElementTree.SubElement(root, 'Resources', id='Trial')
    files = ['resources.xml']
    for name, illustration, frames in graphics:
        filename = f'{name}.png'
        illustration().save_png(destination / filename)
        files.append(filename)
        ElementTree.SubElement(trial, 'Image', id=f'TRIAL_{name.upper()}', path=f'/demo/{name}', cols=str(frames))
    for name, duration, pitch, sweep, overtone in effects:
        filename = f'{name}.wav'
        save_effect(destination / filename, duration, pitch, sweep, overtone)
        files.append(filename)
        ElementTree.SubElement(trial, 'Sound', id=f'TRIAL_{name.upper()}', path=f'/demo/{name}')

    ElementTree.indent(root)
    ElementTree.ElementTree(root).write(destination / 'resources.xml', encoding='utf-8', xml_declaration=True)
    (destination / 'manifest.json').write_text(json.dumps({'files': files}, indent=2) + '\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    generate(args.destination)


if __name__ == '__main__':
    main()
