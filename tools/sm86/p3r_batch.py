#!/usr/bin/env python3
"""P3R: translate the shaders dumped by the runtime (sh_<hash>.code + sh_<hash>.ctrl, written to
<datos>/shaders by nvnProgramSetShaders) to SPIR-V: SM86 SASS -> GLSL (sm86/translate) -> glslangValidator.

  python3 tools/sm86/p3r_batch.py DUMP_DIR OUT_DIR [--spec build/sm86/instructions.json] [--workers 4]

Per shader it writes OUT_DIR/sh_<hash>.spv and .json (the translator's reflection + stage); a summary goes to
OUT_DIR/resumen.txt. Stage of graphics programs comes from their SPH header, else control+0x54 >> 16 (0 vertex,
1 fragment, 2 geometry, 5 compute);
the compute workgroup shape from control+0x58 (glsl.compute_shape)."""
import argparse, collections, json, re, struct, subprocess, sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
for sub in ("decode", "translate", "translate/frontend"):
    sys.path.insert(0, str(ROOT / sub))
import program as prog  # noqa: E402
import glsl  # noqa: E402

STAGE = {0: "vs", 1: "ps", 2: "gs", 5: "cs"}
EXT = {"vs": "vert", "ps": "frag", "cs": "comp", "gs": "geom"}
_dec = None


def iface(text):
    """Interfaz del GLSL traducido para el runtime: locaciones de entrada/salida, colores y el UBO Support."""
    ins = sorted({int(m) for m in re.findall(r"location = (\d+)\)\s+(?:flat |noperspective |smooth )?in\s", text)})
    outs = sorted({int(m) for m in re.findall(r"location = (\d+)\)\s+(?:flat |noperspective |smooth )?out\s+\w+\s+out_attr", text)})
    color = sorted({int(m) for m in re.findall(r"out\s+\w+\s+out_color(\d+)", text)})
    return {"in": ins, "out": outs, "color": color, "support": "uniform Support" in text}


def init(spec):
    global _dec
    _dec = prog.Decoder(Path(spec))


def sph_stage(code):
    """Etapa segun la cabecera SPH del propio codigo (CommonWord0: tipo 4:0, etapa 13:10). None si no parece SPH."""
    if len(code) < 0x50:
        return None
    w = struct.unpack_from("<I", code, 0)[0]
    kind, st = w & 0x1f, (w >> 10) & 0xf
    if (w >> 16) & 0x1f != 0x0c:  # presentes en todos los SPH de este juego (bytes 2 = 0x0c)
        return None
    if kind == 2 and st == 5:
        return "ps"
    if kind == 1 and st in (1, 4):
        return {1: "vs", 4: "gs"}[st]
    return None


def one(args):
    cf, out, keep_glsl = args
    cf, out = Path(cf), Path(out)
    ctrl_f = cf.with_suffix(".ctrl")
    if not ctrl_f.exists():
        return cf.stem, "sin control", ""
    code, ctrl = cf.read_bytes(), ctrl_f.read_bytes()
    if len(ctrl) < 0x60:
        return cf.stem, "control corto", ""
    st = struct.unpack_from("<I", ctrl, 0x54)[0] >> 16
    stage = STAGE.get(st)
    if stage != "cs":  # el control de algunos programas graficos no es el suyo: manda la SPH
        stage = sph_stage(code) or stage
    if not stage:
        return cf.stem, f"etapa {st} sin soporte", ""
    try:
        sph, insns = _dec.program(code, stage)
        shape = glsl.compute_shape(ctrl) if stage == "cs" else None
        c1f = cf.with_suffix(".c1")  # constantes propias del programa (tabla de saltos de BRX), si existen
        c1 = c1f.read_bytes() if c1f.exists() else b""
        text, refl = glsl.translate(sph, insns, stage, shape, c1)
    except glsl.Unsupported as e:
        return cf.stem, "Unsupported", str(e)[:140]
    except Exception as e:  # noqa: BLE001
        return cf.stem, "excepcion", f"{type(e).__name__}: {str(e)[:120]}"
    src = out / f"{cf.stem}.{EXT[stage]}"
    src.write_text(text)
    spv = out / f"{cf.stem}.spv"
    r = subprocess.run(["glslangValidator", "-V", "--target-env", "vulkan1.2", str(src), "-o", str(spv)],
                       capture_output=True, text=True)
    if not keep_glsl:
        src.unlink(missing_ok=True)
    if r.returncode != 0:
        spv.unlink(missing_ok=True)
        first = next((l for l in (r.stdout + r.stderr).splitlines() if "ERROR" in l), "?")
        return cf.stem, "glslang", first[:140]
    (out / f"{cf.stem}.json").write_text(json.dumps({"stage": stage, "refl": refl, "io": iface(text)}, default=str))
    return cf.stem, "ok", stage


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dump_dir")
    ap.add_argument("out_dir")
    ap.add_argument("--spec", default=str(ROOT / "build/sm86/instructions.json"))
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--keep-glsl", action="store_true")
    a = ap.parse_args()
    out = Path(a.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    files = sorted(Path(a.dump_dir).rglob("sh_*.code"))
    print(f"{len(files)} shaders en {a.dump_dir}")
    st, why = collections.Counter(), collections.Counter()
    with ProcessPoolExecutor(a.workers, initializer=init, initargs=(a.spec,)) as ex:
        for name, res, info in ex.map(one, [(f, out, a.keep_glsl) for f in files], chunksize=8):
            st[res if res != "ok" else f"ok {info}"] += 1
            if res not in ("ok",):
                why[f"{res}: {info}"] += 1
    lines = [f"programas: {len(files)}"] + [f"  {k}: {v}" for k, v in sorted(st.items())]
    lines += ["motivos de fallo:"] + [f"  {v:5d} {k}" for k, v in why.most_common(30)]
    (out / "resumen.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
