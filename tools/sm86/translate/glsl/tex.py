"""SM86 -> GLSL, glsl.core.Builder methods for textures and images. A mixin: it uses the Builder's operand helpers (src_u,
dst...) and state."""

from typing import ClassVar

from program import Insn

from glsl.common import PT, RZ, URZ, Unsupported, reg


class TexOps:
    def _nvn2_sampler(self, h: str, st: str) -> str:
        v = st.removeprefix("sampler").removesuffix("Shadow")
        self.nvn2_tex_types.add(st)
        return f"{st}(BLT{v}[nonuniformEXT(({h}) & 0xFFFFFu)], BLS[nonuniformEXT(({h}) >> 20u)])"
    def _tex_expr(self, i: Insn, st: str, rs: int | None = None):
        if i.has("bank5") and i.has("tsPtrIdx"):
            k = (i.v("bank5"), i.v("tsPtrIdx")); self.textures.setdefault(k, st); return f"t{k[0]}_{k[1]}", k
        if i.has("URc"):
            u = i.v("URc")
            if u != URZ: self.uregs.add(u)
            return self._nvn2_sampler("0u" if u == URZ else f"ur{u}", st), None
        if rs is not None:
            if rs != RZ: self.regs.add(rs)
            return self._nvn2_sampler(reg(rs), st), None
        for fname in ("Rc", "Rb"):
            if i.has(fname):
                s = i.v(fname)
                if s != RZ: self.regs.add(s)
                return self._nvn2_sampler(reg(s), st), None
        return self._nvn2_sampler("0u", st), None
    def txq(self, i: Insn) -> str:
        """TXQ TEX_HEADER_DIMENSION: width, height, depth/layers, levels of the texture at lod Ra."""
        if i.sym("query") == "TEX_HEADER_TEXTURE_TYPE":
            d = i.v("Rd")
            if d != RZ: self.regs.add(d); return f"r{d} = 2u;"
            return ""
        if i.sym("query") != "TEX_HEADER_DIMENSION":
            raise Unsupported(f"TXQ {i.sym('query')}")
        t, key = self._tex_expr(i, "sampler2D", i.v("Rb") if i.has("Rb") else None)
        if key is not None: self.txq_tex.add(key); size = f"txqsz_{key[0]}_{key[1]}(int({self.src_u(i, 'a')}))"
        else: size = f"ivec3(textureSize({t}, int({self.src_u(i, 'a')})), 1)"
        comps = [f"uint(sz[{k}])" for k in range(3)] + [f"uint(textureQueryLevels({t}))"]
        rd, rd2 = i.v("Rd"), i.v("Rd2")
        dests = [rd, rd + 1 if rd != RZ else RZ, rd2, rd2 + 1 if rd2 != RZ else RZ]
        outs, comp, mask = [], 0, i.v("wmsk", 0xF)
        for c in range(4):
            if mask >> c & 1:
                d = dests[comp]
                comp += 1
                if d != RZ:
                    self.regs.add(d)
                    outs.append(f"r{d} = {comps[c]};")
        return f"{{ ivec3 sz = {size}; {' '.join(outs)} }}" if outs else ""

    # Images: bound like textures (handle at c[bank5][tsPtrIdx * 4], named i<bank>_<idx>), declared without a format
    # (shaderStorageImageRead/WriteWithoutFormat) and as float images (hypothesis: an integer image would need its
    # format from the descriptor). Coordinates are integers from Ra, the array layer after the coordinates.
    IMG: ClassVar[dict[str, tuple[str, int]]] = {"1D": ("1D", 1), "1D_BUFFER": ("Buffer", 1), "2D": ("2D", 2), "3D": ("3D", 3),
                                                 "1D_ARRAY": ("1DArray", 2), "2D_ARRAY": ("2DArray", 3)}  # fmt: skip

    def image(self, i: Insn) -> tuple[str, str, int]:
        dim = i.sym("dim")
        if dim not in self.IMG or i.sym("clamp") not in ("IGN", ""):
            raise Unsupported(f"{i.op} {dim} {i.sym('clamp')}")
        name, n = self.IMG[dim]
        a = i.v("Ra")
        if a != RZ:
            self.regs.update(range(a, a + n))
        coords = [f"int({reg(a + k if a != RZ else RZ)})" for k in range(n)]
        vec = coords[0] if n == 1 else f"ivec{n}({', '.join(coords)})"
        kind = "uimage" if i.op in ("SURED", "SUATOM") else "image"; itype = f"{kind}{name}"
        if i.has("bank5") and i.has("tsPtrIdx"):
            key = (i.v("bank5"), i.v("tsPtrIdx")); self.images[key] = itype; iexpr = f"i{key[0]}_{key[1]}"
        elif i.has("URc"):
            u = i.v("URc"); self.uregs.add(u) if u != URZ else None; self.nvn2_img_types.add(itype); iexpr = f"BLI_{itype}[nonuniformEXT(({'0u' if u == URZ else f'ur{u}'}) & 0xFFFFFu)]"
        else:
            hreg = next((i.v(fn) for fn in ("Rc", "Rb") if i.has(fn)), None)
            if hreg is None:
                raise Unsupported(f"{i.cls}: image handle")
            if hreg != RZ: self.regs.add(hreg)
            self.nvn2_img_types.add(itype)
            iexpr = f"BLI_{itype}[nonuniformEXT(({reg(hreg)}) & 0xFFFFFu)]"
        return iexpr, vec, {"R": 1, "RG": 2, "RGBA": 4}.get(i.sym("rgba"), 0)

    def sust(self, i: Insn) -> str:
        img, vec, n = self.image(i)
        if not n:
            raise Unsupported(f"SUST.{i.sym('rgba')}")
        b = i.v("Rb")
        vals = [f"uintBitsToFloat({reg(b + k if b != RZ else RZ)})" for k in range(n)] + ["0.0"] * (4 - n)
        if b != RZ:
            self.regs.update(range(b, b + n))
        return f"imageStore({img}, {vec}, vec4({', '.join(vals)}));"

    IMG_ATOM: ClassVar[dict[str, str]] = {"EXCH": "imageAtomicExchange", "ADD": "imageAtomicAdd", "MIN": "imageAtomicMin", "MAX": "imageAtomicMax",
                                          "AND": "imageAtomicAnd", "OR": "imageAtomicOr", "XOR": "imageAtomicXor"}  # fmt: skip

    def sured(self, i: Insn) -> str:
        """SURED: an atomic on a 32-bit texel with no result (Ryujinx SuRed); the image as r32ui (hypothesis: the
        texture is a 32-bit integer one; a float one would need its bits)."""
        op = self.IMG_ATOM.get(i.sym("op"))
        if op is None or i.sym("sz") not in ("32", "U32"):
            raise Unsupported(f"{i.op}.{i.sym('op')}.{i.sym('sz')}")
        img, vec, _ = self.image(i)
        b = i.v("Rb")
        if b != RZ:
            self.regs.add(b)
        return f"{op}({img}, {vec}, {reg(b)});"

    def suatom(self, i: Insn) -> str:
        """SUATOM: SURED that also writes the texel's old value to Rd (Ryujinx SuAtom), 32-bit only."""
        if i.v("Pu", PT) != PT:
            raise Unsupported("SUATOM with predicate out")
        call = self.sured(i).removesuffix(";")
        d = i.v("Rd")
        if d == RZ:
            return f"{call};"
        self.regs.add(d)
        return f"r{d} = {call};"

    def suld(self, i: Insn) -> str:
        if i.v("Pu", PT) != PT:
            raise Unsupported("SULD with predicate")
        img, vec, n = self.image(i)
        if not n:
            raise Unsupported(f"SULD.{i.sym('rgba')}")
        d, out = i.v("Rd"), []
        for k in range(n):
            if d != RZ:
                self.regs.add(d + k)
                out.append(f"r{d + k} = floatBitsToUint(iv[{k}]);")
        return f"{{ vec4 iv = imageLoad({img}, {vec}); {' '.join(out)} }}" if out else ""

    # ---- textures
    DIMS: ClassVar[dict[str, tuple[str, int, bool]]] = {
        "1D": ("1D", 1, False), "1D_BUFFER": ("Buffer", 1, False), "1D_BUFFER": ("Buffer", 1, False), "2D": ("2D", 2, False), "3D": ("3D", 3, False), "CUBE": ("Cube", 3, False),
        "ARRAY_1D": ("1DArray", 1, True), "ARRAY_2D": ("2DArray", 2, True), "ARRAY_CUBE": ("CubeArray", 3, True),
    }  # fmt: skip

    def tex(self, i: Insn) -> str:
        """TEX on a bound texture (handle at c[bank5][tsPtrIdx * 4], named t<bank>_<idx>). Source registers as Mesa
        NAK's nak_nir_lower_tex.c (MIT) packs them for SM70+: group 0 = [array index (u32)] + coordinates in Ra...,
        group 1 = [lod or bias] + [depth reference] in Rb...; the scalar form (.SCR) puts the whole list (at most 4)
        as 1 -> Ra; 2 -> Ra, Rb; 3 -> Ra, Ra+1, Rb; 4 -> Ra, Ra+1, Rb, Rb+1. For .SCR with a lod NAK has no case; the
        same split is used (hypothesis until checked on a picture). Results: the components set in wmsk, in order, to
        Rd, Rd+1, Rd2, Rd2+1."""
        dim = i.sym("paramA")
        aoffi = i.sym("aoffi") == "AOFFI"
        gather = i.op == "TLD4"
        ptp = gather and i.sym("toff") == "PTP"
        if dim not in self.DIMS:
            raise Unsupported(f"{i.op} {dim} {i.sym('aoffi')}{i.sym('toff')}")
        name, ncoord, is_array = self.DIMS[dim]
        lod, dc = i.sym("lodlc"), i.sym("dc") == "DC"
        g0 = (["idx"] if is_array else []) + [f"c{k}" for k in range(ncoord)]
        # the second group: lod or bias, the packed offsets (AOFFI), the depth reference (Ryujinx's TEX order)
        g1 = (["lod"] if lod in ("LL", "LB") else []) + (["off"] if aoffi else []) + (["p0", "p1"] if ptp else [])
        g1 += ["ref"] if dc else []
        regs: dict[str, str] = {}
        a, b = i.v("Ra"), i.v("Rb")
        if i.sym("scr") == "SCR":
            seq = g0 + g1
            if len(seq) > 4:
                raise Unsupported(f"TEX.SCR with {len(seq)} sources")
            spots = {1: [a], 2: [a, b], 3: [a, a + 1, b], 4: [a, a + 1, b, b + 1]}[len(seq)]
            regs = dict(zip(seq, spots, strict=True))
        else:
            regs = {n: a + k for k, n in enumerate(g0)} | {n: b + k for k, n in enumerate(g1)}
        for r in regs.values():
            if r != RZ:
                self.regs.add(r)

        def f(n: str) -> str:
            return f"uintBitsToFloat({reg(regs[n])})"

        coords = [f(f"c{k}") for k in range(ncoord)]
        sampler = f"sampler{name}{'Shadow' if dc else ''}"
        scr_handle = None
        if not i.has("bank5") and not i.has("URc"):
            scr_handle = (b + 1 if (b != RZ and (len(g0) + len(g1)) >= 2) else b) if i.sym("scr") == "SCR" else (b + len(g1) if b != RZ else RZ)
        t, key = self._tex_expr(i, sampler, scr_handle)
        if aoffi:
            lvl = f"int({f('lod')})" if lod == "LL" else "0"
            for k in range(ncoord):
                off = f"float(bitfieldExtract(int({reg(regs['off'])}), {4 * k}, 4))"
                coords[k] = f"({coords[k]} + {off} / float(textureSize({t}, {lvl}).{'xyz'[k]}))"
        if is_array:
            coords.append(f"float({reg(regs['idx'])})")
        if dc:
            coords.append(f("ref"))
        vec = coords[0] if len(coords) == 1 else f"vec{len(coords)}({', '.join(coords)})"
        if key is not None:
            self.textures[key] = sampler
        if dc and lod == "LL":
            self.uses_shadow_lod = True  # textureLod on array and cube shadow samplers
        if ptp:
            # One offset per texel: 4 signed bytes x, y per texel in two registers (Mesa NAK nak_nir_lower_tex.c:309-316).
            # Texel k is the (i0, j0) texel (.w) of a gather at offset k, as GLSL's textureGatherOffsets defines it;
            # one gather each, since the offsets are not constant here.
            ch = "" if dc else f", {({'R': 0, 'G': 1, 'B': 2, 'A': 3}[i.sym('comp') or 'R'])}"
            args = self.split_ref(coords) if dc else vec
            offs = [
                f"ivec2(bitfieldExtract(int({reg(regs[f'p{k // 2}'])}), {16 * (k % 2)}, 8), "
                f"bitfieldExtract(int({reg(regs[f'p{k // 2}'])}), {16 * (k % 2) + 8}, 8))"
                for k in range(4)
            ]
            call = f"vec4({', '.join(f'textureGatherOffset({t}, {args}, {o}{ch}).w' for o in offs)})"
        elif gather:
            if aoffi:
                vec = f"vec{ncoord}({' , '.join(coords[:ncoord])})"
            ch = {"R": 0, "G": 1, "B": 2, "A": 3}[i.sym("comp") or "R"]
            call = f"textureGather({t}, {vec}, {ch})" if not dc else f"textureGather({t}, {self.split_ref(coords)})"
        elif lod == "LZ":
            call = f"textureLod({t}, {vec}, 0.0)" if not dc else f"textureGrad({t}, {vec}, {self.zero_grad(name)})"
        elif lod == "LL":
            call = f"textureLod({t}, {vec}, {f('lod')})"
        elif lod == "LB":
            call = f"texture({t}, {vec}, {f('lod')})"
        elif lod in ("nolodlc", ""):
            call = f"texture({t}, {vec})"
        else:
            raise Unsupported(f"TEX lod mode {lod}")
        if dc and not gather:
            call = f"vec4({call}, 0.0, 0.0, 1.0)"
        outs = self.tex_outs(i)
        return f"{{ vec4 tv = {call}; {' '.join(outs)} }}" if outs else ""

    def tex_outs(self, i: Insn) -> list[str]:
        """The components set in wmsk, in order, from tv to Rd, Rd+1, Rd2, Rd2+1. With .F16 (f16rm) two components
        share a register as packed halves (the first in the low half): the menus' text sampled the font's alpha with
        TEX.F16 and read it with HADD2, and a 32-bit float there discarded every glyph (31/10/2026)."""
        rd, rd2 = i.v("Rd"), i.v("Rd2")
        dests = [rd, rd + 1 if rd != RZ else RZ, rd2, rd2 + 1 if rd2 != RZ else RZ]
        comps = [c for c in range(4) if i.v("wmsk", 0xF) >> c & 1]
        if i.v("f16rm", 0):
            # (c0, c1) to Rd, (c2, c3) to Rd2, or Rd+1 without one (eden-nx2 lower_to_maxwell.h:1532-1543): Rd+1 for
            # both dropped the alpha of the button icons next to the title's «Pulsa», read from Rd2 (01/11/2026).
            dests = [rd, rd2 if rd2 != RZ else dests[1]]
            pairs = [comps[k : k + 2] for k in range(0, len(comps), 2)]
            vals = [f"packHalf2x16(vec2(tv[{p[0]}], {f'tv[{p[1]}]' if len(p) > 1 else '0.0'}))" for p in pairs]
        else:
            vals = [f"floatBitsToUint(tv[{c}])" for c in comps]
        outs = []
        for d, v in zip(dests, vals, strict=False):
            if d != RZ:
                self.regs.add(d)
                outs.append(f"r{d} = {v};")
        return outs

    @staticmethod
    def split_ref(coords: list[str]) -> str:
        """textureGather on a shadow sampler takes the coordinates and the reference as separate arguments."""
        p = coords[:-1]
        return f"{p[0] if len(p) == 1 else f'vec{len(p)}({chr(44).join(p)})'}, {coords[-1]}"

    def tld(self, i: Insn) -> str:
        """TLD (texelFetch): integer coordinates and array index, same register packing as TEX; .LZ lod 0, .LL lod
        in group 1. .MS: the sample index last in group 1 (Mesa NAK nak_nir_lower_tex.c:377-378), on a 2D or 2D array
        multisample texture, whose fetch takes the sample instead of a lod. Offsets are not handled."""
        dim = i.sym("paramA")
        ms = i.sym("ms") == "MS"
        if dim not in self.DIMS or i.sym("aoffi") == "AOFFI" or "Cube" in self.DIMS[dim][0] or (ms and "2D" not in dim):
            raise Unsupported(f"TLD {dim} {i.sym('ms')} {i.sym('aoffi')}")
        name, ncoord, is_array = self.DIMS[dim]
        lod = i.sym("lodlc")
        if ms:
            name = name.replace("2D", "2DMS")
            if lod == "LL":
                raise Unsupported("TLD.MS with a lod")
        g0 = (["idx"] if is_array else []) + [f"c{k}" for k in range(ncoord)]
        g1 = (["lod"] if lod == "LL" else []) + (["ms"] if ms else [])
        a, b = i.v("Ra"), i.v("Rb")
        if i.sym("scr") == "SCR":
            seq = g0 + g1
            if len(seq) > 4:
                raise Unsupported("TLD.SCR with more than 4 sources")
            regs = dict(zip(seq, {1: [a], 2: [a, b], 3: [a, a + 1, b], 4: [a, a + 1, b, b + 1]}[len(seq)], strict=True))
        else:
            regs = {n: a + k for k, n in enumerate(g0)} | {n: b + k for k, n in enumerate(g1)}
        self.regs.update(r for r in regs.values() if r != RZ)
        ints = [f"int({reg(regs[f'c{k}'])})" for k in range(ncoord)] + (
            [f"int({reg(regs['idx'])})"] if is_array else []
        )
        vec = ints[0] if len(ints) == 1 else f"ivec{len(ints)}({', '.join(ints)})"
        scr_handle = None
        if not i.has("bank5") and not i.has("URc"):
            scr_handle = (b + 1 if (b != RZ and (len(g0) + len(g1)) >= 2) else b) if i.sym("scr") == "SCR" else (b + len(g1) if b != RZ else RZ)
        # A bound 1D texture read with texelFetch at lod 0 is a buffer texture (UE4's manual vertex fetch: position,
        # tangent and texcoord SRVs); SASS says 1D for both, and the descriptor the game binds is a buffer.
        texbuf = name == "1D" and i.has("bank5") and lod != "LL" and not ms
        if texbuf:
            name = "Buffer"
        t, _ = self._tex_expr(i, f"sampler{name}", scr_handle)
        lv = f"int({reg(regs['ms' if ms else 'lod'])})" if ms or lod == "LL" else "0"
        call = f"texelFetch({t}, {vec})" if texbuf else f"texelFetch({t}, {vec}, {lv})"
        outs = self.tex_outs(i)
        return f"{{ vec4 tv = {call}; {' '.join(outs)} }}" if outs else ""

    def tmml(self, i: Insn) -> str:
        """TMML as Ryujinx InstEmitTexture.cs EmitTmml (MIT): sources [array index] + coordinates from Ra; component
        0 is textureQueryLod().y and 1 is .x (the instruction's order is GLSL's reversed), each * 256 as an integer."""
        dim = i.sym("paramA")
        if dim not in self.DIMS:
            raise Unsupported(f"TMML {dim}")
        name, ncoord, is_array = self.DIMS[dim]
        a = i.v("Ra")
        idx = 1 if is_array else 0
        coords = [f"uintBitsToFloat({reg(a + idx + k)})" for k in range(ncoord)]
        self.regs.update(r for r in range(a, a + idx + ncoord) if r != RZ)
        vec = coords[0] if ncoord == 1 else f"vec{ncoord}({', '.join(coords)})"
        t, _ = self._tex_expr(i, f"sampler{name}")
        rd, rd2 = i.v("Rd"), i.v("Rd2")
        dests = [rd, rd + 1 if rd != RZ else RZ, rd2, rd2 + 1 if rd2 != RZ else RZ]
        outs, comp, mask = [], 0, i.v("wmsk", 0xF)
        for c in range(4):
            if mask >> c & 1:
                d = dests[comp]
                comp += 1
                if d == RZ:
                    continue
                self.regs.add(d)
                outs.append(f"r{d} = {'uint(int(lq[' + str(c ^ 1) + '] * 256.0))' if c < 2 else '0u'};")
        return f"{{ vec2 lq = textureQueryLod({t}, {vec}); {' '.join(outs)} }}" if outs else ""

    @staticmethod
    def zero_grad(name: str) -> str:
        n = {"1D": 1, "Buffer": 1, "2D": 2, "3D": 3, "Cube": 3, "1DArray": 1, "2DArray": 2, "CubeArray": 3}[name]
        z = "0.0" if n == 1 else f"vec{n}(0.0)"
        return f"{z}, {z}"
