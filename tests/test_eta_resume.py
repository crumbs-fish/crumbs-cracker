#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跑前 ETA 与断点续爆记账的回归测试（不依赖真引擎）。

只测纯逻辑：时长格式化、速度解析、组合数换算、resume.json 往返与签名敏感性、
以及 --resume 在 hashcat 8 之前/之后的行为分支。
"""
import argparse
NL = chr(10)
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import crumbs_cracker as cc  # noqa: E402


def make_args(tmp, **kw):
    archive = pathlib.Path(tmp) / 'a.zip'
    if not archive.exists():
        archive.write_bytes(b'PK\x03\x04dummy')
    base = dict(
        archive=archive, attack='mask', wordlist=None, mask='?d', charset1=None,
        len_min=None, len_max=None, engine='auto', state_dir=pathlib.Path(tmp),
        json=False, dry_run=False, no_eta=False, bench=False, resume=False, fresh=False,
    )
    base.update(kw)
    return argparse.Namespace(**base)


def main():
    ok = True

    def check(name, cond, detail=''):
        nonlocal ok
        if cond:
            print('ok  ' + name)
        else:
            print('FAIL %s %s' % (name, detail))
            ok = False

    # 1. 时长格式化
    check('dur-none', cc._fmt_duration(None) == '未知', cc._fmt_duration(None))
    check('dur-sub-second', cc._fmt_duration(0.4) == '不到 1 秒', cc._fmt_duration(0.4))
    check('dur-seconds', cc._fmt_duration(42) == '42 秒', cc._fmt_duration(42))
    check('dur-minutes', cc._fmt_duration(90) == '1.5 分钟', cc._fmt_duration(90))
    check('dur-hours', cc._fmt_duration(7200) == '2.0 小时', cc._fmt_duration(7200))
    check('dur-years', cc._fmt_duration(3.2e8).endswith('年'), cc._fmt_duration(3.2e8))

    # 2. hashcat 速度解析（取最大值，带单位）
    bench = 'Speed.#1.........:  1334.4 MH/s (59.62ms) @ Accel:16 Loops:512 Thr:256 Vec:1\n' \
            'Speed.#*.........:   12.5 kH/s\n'
    check('speed-parse', cc._parse_speed(bench) == 1334400000.0, cc._parse_speed(bench))
    check('speed-none', cc._parse_speed('no speed here') is None)

    # 3. 组合数换算
    with tempfile.TemporaryDirectory() as tmp:
        wl = pathlib.Path(tmp) / 'w.txt'
        wl.write_text('a\nb\nc\n', encoding='utf-8')
        mask_args = make_args(tmp, attack='mask', mask='?d?d')
        check('keyspace-mask', cc._round_keyspace(mask_args) == 100, cc._round_keyspace(mask_args))
        hyb = make_args(tmp, attack='hybrid', mask='?d', wordlist=wl)
        check('keyspace-hybrid', cc._round_keyspace(hyb) == 30, cc._round_keyspace(hyb))
        wla = make_args(tmp, attack='wordlist', wordlist=wl)
        check('keyspace-wordlist', cc._round_keyspace(wla) == 3, cc._round_keyspace(wla))

        # 4. resume.json 往返 + 签名敏感性
        args = make_args(tmp)
        check('resume-missing', cc._load_resume(args) is None)
        cc._save_resume(args, {'done_lengths': [1, 2], 'current': 3})
        loaded = cc._load_resume(args)
        check('resume-roundtrip', loaded and loaded.get('done_lengths') == [1, 2], loaded)
        changed = make_args(tmp, mask='?l')
        check('resume-signature-mismatch', cc._load_resume(changed) is None)
        cc._clear_resume(args)
        check('resume-cleared', cc._load_resume(args) is None)

        # state-dir 优先级
        deep = pathlib.Path(tmp) / 'nested' / 'state'
        env_args = make_args(tmp, state_dir=str(deep))
        check('state-dir-explicit', cc._state_dir(env_args) == deep, cc._state_dir(env_args))

    # 5. hashcat 版本分支：--resume 才考虑 restore，缺 restore 文件时不加参数
    with tempfile.TemporaryDirectory() as tmp:
        args = make_args(tmp, resume=False)
        check('restore-off', cc._hashcat_resume_args(args, '/bin/false') == [])
        args = make_args(tmp, resume=True)
        old = cc._hashcat_session_file
        cc._hashcat_session_file = lambda session=cc._HC_SESSION: pathlib.Path(tmp) / 'nope.restore'
        try:
            check('restore-missing-file', cc._hashcat_resume_args(args, '/bin/false') == [])
            real = pathlib.Path(tmp) / 'yes.restore'
            real.write_text('x', encoding='utf-8')
            cc._hashcat_session_file = lambda session=cc._HC_SESSION: real
            old_major = cc._hashcat_major
            cc._hashcat_major = lambda tool: 7
            check('restore-hc7', cc._hashcat_resume_args(args, '/bin/false') == ['--restore'])
            cc._hashcat_major = lambda tool: 8
            check('restore-hc8', cc._hashcat_resume_args(args, '/bin/false') == [])
            cc._hashcat_major = old_major
        finally:
            cc._hashcat_session_file = old

    # 6. 测速与缓存（假 hashcat，不碰真引擎）
    with tempfile.TemporaryDirectory() as tmp:
        fake = pathlib.Path(tmp) / 'hashcat'
        fake.write_text('#!/bin/sh' + NL + 'if [ "$1" = "--version" ]; then echo "v6.2.6"; exit 0; fi' + NL
                        + 'echo "Speed.#1.........:  1334.4 MH/s"' + NL, encoding='utf-8')
        fake.chmod(0o755)
        args = make_args(tmp)
        speed, source = cc._hashcat_speed(fake, '17225', args)
        check('bench-measure', speed == 1334400000.0 and source == '实测', (speed, source))
        speed2, source2 = cc._hashcat_speed(fake, '17225', args)
        check('bench-cache', speed2 == speed and source2 == '缓存', (speed2, source2))
        check('hashcat-major', cc._hashcat_major(fake) == 6, cc._hashcat_major(fake))

    print('RESULT', 'PASS' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
