#!/usr/bin/env python3
"""ROM-free tests for the Magi-Nation opcode parse and script walker.

The fake ROM is built in memory; every byte is invented, so no cartridge
data is needed.  Opcode metadata is read from src/mn/Opcodes.lua, which is
what the port's ScriptVM uses.
"""

import re
import sys
from pathlib import Path
from unittest import TestCase, main

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import mn_secrets  # noqa: E402
import mn_story_graph as G  # noqa: E402

BANK_SIZE = 0x4000
OPCODES_LUA = ROOT / "src" / "mn" / "Opcodes.lua"

# Kinds mn_story_graph.Rom.insn() treats as variable length; LEN values outside
# this set are plain byte counts.
VARIABLE_KINDS = {
    "pick", "range7", "exact5", "expr3", "expr_w", "expr_wb", "strip",
    "blk0", "blk8e", "blk3", "repeat2", "rec3", "rec4", "rec5", "rec6",
    "tab",
}


def make_rom(banks=4):
    return bytearray(banks * BANK_SIZE)


def poke(data, bank, ptr, payload):
    """Copy payload to a banked address and return the flat ROM offset."""
    o = G.off(ptr, bank)
    data[o:o + len(payload)] = bytes(payload)
    return o


def entry_rom():
    """One map-entry script: 65 map load, 46 jump, 12 END, plus decoys.

    Decoy bytes after the jump and after END fail to decode, so they would
    show up as unsized ops if the walker fell through either point.
    """
    data = make_rom()
    root = poke(data, 0x02, 0x4100, [0x65, 0x0F, 0x40, 0x4F])
    jump = poke(data, 0x02, 0x4104, [0x46, 0x00, 0x42])
    poke(data, 0x02, 0x4107, [0xEA])
    end = poke(data, 0x02, 0x4200, [0x12])
    poke(data, 0x02, 0x4201, [0xEA])
    return data, root, jump, end


class OpcodeTableTest(TestCase):
    def test_lengths_and_end_set_agree_with_lua(self):
        LEN, END, EXPR, NAMES = G.load_opcodes()

        self.assertIsInstance(LEN, dict)
        self.assertIsInstance(END, set)
        self.assertIsInstance(EXPR, dict)
        self.assertIsInstance(NAMES, dict)

        for op, size in LEN.items():
            self.assertTrue(0 <= op <= 0xFF)
            if isinstance(size, int):
                # Zero-length ops exist too (0x00, 0x12, ...), so the
                # invariant here is a non-negative byte count.
                self.assertGreaterEqual(size, 0)
            else:
                self.assertIn(size, VARIABLE_KINDS)

        self.assertTrue(END)
        self.assertIn(0x12, END)
        self.assertTrue(NAMES)

        lua = OPCODES_LUA.read_text(encoding="utf-8")
        block = lua[lua.index("M.LEN={"):lua.index("}", lua.index("M.LEN={"))]
        for op in (0x65, 0x46):
            match = re.search(r"\[0x%02X\]=(\d+)" % op, block)
            self.assertIsNotNone(match, "M.LEN has no plain size for op %02X" % op)
            self.assertIsInstance(LEN[op], int)
            self.assertEqual(LEN[op], int(match.group(1)))


class BankedAddressTest(TestCase):
    def test_off_and_loc_round_trip(self):
        for bank in (0x00, 0x01, 0x02, 0x03, 0x21, 0x7F):
            for ptr in (0x4000, 0x400F, 0x4321, 0x7FFF):
                o = G.off(ptr, bank)
                self.assertEqual(o, bank * BANK_SIZE + ptr - BANK_SIZE)
                self.assertEqual(G.loc(o), "%02X:%04X" % (bank, ptr))


class DecodeWalkTest(TestCase):
    def test_decode_reads_map_load_operand(self):
        data, root, _, _ = entry_rom()
        rom = G.Rom(data)

        effect, size, op = G.decode(rom, root)

        self.assertEqual(op, 0x65)
        self.assertEqual(size, rom.LEN[0x65] + 1)
        self.assertEqual(effect["load_map"], 1)
        self.assertEqual(effect["at"], "02:4100")

    def test_walk_follows_46_jump_to_end(self):
        data, _, _, _ = entry_rom()
        rom = G.Rom(data)

        effects, bad = G.walk(rom, 0x02, 0x4100)

        self.assertEqual(bad, [])
        by_at = {e["at"]: e for e in effects}
        self.assertEqual(len(effects), 3)
        self.assertEqual(by_at["02:4100"]["op"], "65")
        self.assertEqual(by_at["02:4100"]["load_map"], 1)
        self.assertEqual(by_at["02:4104"]["op"], "46")
        self.assertEqual(by_at["02:4200"]["op"], "12")
        self.assertNotIn("02:4107", by_at)
        self.assertNotIn("02:4201", by_at)

    def test_walk_stops_at_limit_on_a_loop(self):
        data = make_rom()
        base = 0x4300
        count = 8
        for i in range(count):
            ptr = base + 3 * i
            target = base + 3 * ((i + 1) % count)
            poke(data, 0x02, ptr, [0x46, target & 0xFF, target >> 8])
        rom = G.Rom(data)

        effects, bad = G.walk(rom, 0x02, base, limit=4)

        self.assertEqual(bad, [])
        self.assertEqual(len(effects), 4)
        self.assertEqual([e["op"] for e in effects], ["46"] * 4)
        self.assertEqual(len({e["at"] for e in effects}), 4)

        # Past the loop length the walker sees each block once and drains.
        effects, bad = G.walk(rom, 0x02, base, limit=count + 4)
        self.assertEqual(bad, [])
        self.assertEqual(len(effects), count)


class SecretsBlockGraphTest(TestCase):
    def test_build_blocks_yields_map_and_jump_edges(self):
        data, root, jump, end = entry_rom()
        rom = G.Rom(data)

        entries = G.find_entries(rom)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["map"], 1)

        blocks, roots = mn_secrets.build_blocks(rom)

        self.assertEqual(blocks[root]["ops"], [root, jump])
        self.assertEqual(blocks[root]["edges"], [("jr", end)])
        self.assertEqual(blocks[end]["ops"], [end])
        self.assertEqual(blocks[end]["edges"], [])
        self.assertEqual(roots, {root: {1}})


if __name__ == "__main__":
    main()
