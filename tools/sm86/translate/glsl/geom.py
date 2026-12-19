"""Geometry stage of an SM86 program: straight-line pass-through programs only.

The shape handled (P3R, e.g. a layered-rendering pass-through): the primitive's vertex indices are built with IMAD
(idx = n * R + k), ISBERD turns each into a vertex handle, ALD reads the attributes of that vertex through the handle,
AST writes them to the output vertex and OUT.EMIT emits it. The code is simulated symbolically: every register holds
("in", vertex, attribute byte address) or nothing; anything else that matters (control flow, arithmetic on loaded
values) raises Unsupported. The vertex-validity guards (predicated MOVs of 0x80000000 into a handle) are ignored: they
only fire for degenerate primitives. AST 0x64 is gl_Layer (raw 32-bit), 0x70 position, 0x80 + 16 i generic i."""
from __future__ import annotations

IGNORED = {"LEPC", "MOV", "IADD3", "BMOV", "S2R", "PRMT", "ISETP", "NOP", "EXIT", "BRA", "OUT_FINAL"}


def translate_gs(insns, unsupported):
    handles: dict[int, int] = {}   # register holding an ISBERD handle -> input vertex number
    idx: dict[int, int] = {}       # register holding a vertex index -> input vertex number
    regs: dict[int, tuple] = {}    # register -> ("in", vertex, address)
    ins_used: dict[int, int] = {}  # generic input attribute -> components used (mask)
    outs_used: dict[int, int] = {}
    body: list[str] = []
    verts = 0
    for i in insns:
        op = i.op
        if op == "IMAD":
            sc = i.v("Sc", -1) if i.has("Sc") else None
            d = i.v("Rd")
            # idx = R18 * R13 + Sc: the three vertices of the primitive (Sc = 0 at the first, whose Rc is RZ)
            if i.v("Ra", 255) != 255 and i.v("Rb", 255) != 255:
                idx[d] = sc if i.has("Sc") else 0
            continue
        if op == "ISBERD":
            r = i.v("Ra")
            if r not in idx:
                raise unsupported("GS: ISBERD of an unknown index")
            handles[i.v("Rd")] = idx[r]
            continue
        if op == "ALD":
            rb, d, a, sz = i.v("Rb"), i.v("Rd"), i.v("Ra_offset"), {"32": 1, "64": 2, "128": 4}[i.sym("sz").lstrip("_")]
            if rb not in handles:
                raise unsupported("GS: ALD without a vertex handle")
            for c in range(sz):
                regs[d + c] = ("in", handles[rb], a + 4 * c)
            continue
        if op == "AST":
            rb, a, sz = i.v("Rb"), i.v("Ra_offset"), {"32": 1, "64": 2, "128": 4}[i.sym("sz").lstrip("_")]
            for c in range(sz):
                src = regs.get(rb + c)
                if src is None:
                    raise unsupported("GS: AST of an unloaded register")
                body.append(_store(a + 4 * c, src, ins_used, outs_used))
            continue
        if op == "OUT":
            if i.sym("type") == "EMIT":
                body.append("    EmitVertex();")
                verts += 1
            continue
        if op in IGNORED:
            continue
        raise unsupported(f"GS: {op}")
    if not verts:
        raise unsupported("GS: no EmitVertex")
    head = ["#version 460", "layout(triangles) in;", f"layout(triangle_strip, max_vertices = {verts}) out;"]
    head += [f"layout(location = {a}) in vec4 in_attr{a}[];" for a in sorted(ins_used)]
    head += [f"layout(location = {a}) out vec4 out_attr{a};" for a in sorted(outs_used)]
    text = "\n".join(head + ["void main() {"] + body + ["}", ""])
    refl = {"stage": "gs", "cbufs": [], "sbufs": [], "textures": [], "images": []}
    return text, refl


def _store(addr, src, ins_used, outs_used):
    _, v, a = src
    if 0x80 <= a < 0x280:
        g, c = (a - 0x80) // 16, ((a - 0x80) % 16) // 4
        ins_used[g] = ins_used.get(g, 0) | 1 << c
        val = f"in_attr{g}[{v}].{'xyzw'[c]}"
        raw = f"floatBitsToUint(in_attr{g}[{v}].{'xyzw'[c]})"
    elif 0x70 <= a < 0x80:
        c = (a - 0x70) // 4
        val = f"gl_in[{v}].gl_Position.{'xyzw'[c]}"
        raw = f"floatBitsToUint({val})"
    else:
        raise ValueError(f"GS: input address {a:#x}")
    if 0x70 <= addr < 0x80:
        return f"    gl_Position.{'xyzw'[(addr - 0x70) // 4]} = {val};"
    if addr == 0x64:
        return f"    gl_Layer = int({raw});"
    if 0x80 <= addr < 0x280:
        g, c = (addr - 0x80) // 16, ((addr - 0x80) % 16) // 4
        outs_used[g] = outs_used.get(g, 0) | 1 << c
        return f"    out_attr{g}.{'xyzw'[c]} = {val};"
    raise ValueError(f"GS: output address {addr:#x}")
