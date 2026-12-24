"""The one valid TypeScript project every TypeScript check's valid repository starts from; never shipped.

`build` writes `tssrc/`: the tracked `package.json` and `package-lock.json` of `_testing/typescript_project/` (Vitest's
whole tree, installed from the lock by `npm ci`), a `tsconfig.json`, a `justfile` whose recipe runs `npm ci`, `.gitignore`
ignoring `node_modules/`, and the root `.prettierrc.json`, equal as data to the shipped `prettier-floor.json`. Its
sources hold every export form `jsdoc/require-jsdoc` names that the shipped rules allow, each documented and each used
by another module; a documented export list; the valid neighbours of `naming-convention` (`MAX_ITEMS`, `DEFAULT_X`,
`IpAddress`, `TKey`, `_unused` and a snake_case key); a function at complexity 15; an
`// eslint-disable-next-line <rule> -- <reason>` over a live finding; `engines` in `package.json`; and a line of exactly
120 characters ending in one item. A Svelte component with its `@component` comment is measured by Vitest in a second
Vitest project, so the two projects together reach every statement and branch; `vitest.config.ts` holds the default
export a configuration file may. It declares the `node` pin, read from wise-ci's root `mise.toml`, and `tssrc/e2e/`
as the system location, holding a system test. `assert_toolchain` checks the machine runs what the pin names.
"""

import json
import shutil
import subprocess
import tomllib
from pathlib import Path

from wise_ci._testing.repo import FixtureRepo

ROOT_MISE = Path(__file__).resolve().parents[2] / "mise.toml"
FLOOR_FILE = Path(__file__).resolve().parents[1] / "typescript" / "prettier-floor.json"
LOCK_DIRECTORY = Path(__file__).resolve().with_suffix("")
NODE_PIN = "node"
DIRECTORY = "tssrc"
SYSTEM_TESTS = f"{DIRECTORY}/e2e"
PRETTIERRC = ".prettierrc.json"
PACKAGE_JSON = f"{DIRECTORY}/package.json"
PACKAGE_LOCK = f"{DIRECTORY}/package-lock.json"
GITIGNORE = f"{DIRECTORY}/.gitignore"
GITIGNORE_TEXT = "node_modules/\n"
JUSTFILE = f"{DIRECTORY}/justfile"
JUSTFILE_TEXT = "install:\n    npm ci\n"
TSCONFIG = f"{DIRECTORY}/tsconfig.json"
TSCONFIG_TEXT = """{
  "compilerOptions": {
    "target": "ES2022",
    "module": "ESNext",
    "moduleResolution": "bundler",
    "lib": ["ES2022", "DOM"],
    "strict": true,
    "skipLibCheck": true,
    "noEmit": true
  },
  "include": ["src", "e2e", "vitest.config.ts"]
}
"""
VITEST_CONFIG = f"{DIRECTORY}/vitest.config.ts"
VITEST_CONFIG_TEXT = """import { svelte } from '@sveltejs/vite-plugin-svelte';
import { defineConfig } from 'vitest/config';

export default defineConfig({
  plugins: [svelte()],
  test: {
    projects: [
      {
        extends: true,
        test: { name: 'node', environment: 'node', include: ['src/clean.test.ts'] },
      },
      {
        extends: true,
        resolve: { conditions: ['browser'] },
        test: { name: 'dom', environment: 'jsdom', include: ['src/Card.test.ts'] },
      },
    ],
  },
});
"""
CLEAN = f"{DIRECTORY}/src/clean.ts"
CLEAN_TEXT = """/** The most items a card shows. */
export const MAX_ITEMS = 3;

/** The label a card shows when it is given none. */
export const DEFAULT_X = 'x';

/** Names, kept so that the line below is exactly 120 characters and ends in one item. */
export const ITEMS: readonly string[] = ['i0', 'i1', 'i2', 'i3', 'i4', 'i5', 'i6', 'i7', 'i8', 'i9', 'i10', 'i11', 'a'];

/** A dotted-quad address as text. */
export type IpAddress = string;

/** A value with a key, a name and a field the configuration schema spells in snake_case. */
export interface Keyed<TKey extends string> {
  /** The key. */
  key: TKey;
  /** The name. */
  name: string;
  /** The most items. */
  max_items: number;
}

/** The colours a card takes. */
export enum Colour {
  /** The colour of a calm card. */
  CALM = 'calm',
  /** The colour of a warning card. */
  WARN = 'warn',
}

/** Counts up to a limit. */
export class Counter {
  private count = 0;
  private readonly limit: number;

  /**
   * Make a counter.
   * @param limit The most it counts.
   */
  constructor(limit: number) {
    this.limit = limit;
  }

  /**
   * Count one more, up to the limit.
   * @returns The count.
   */
  next(): number {
    if (this.count < this.limit) {
      this.count += 1;
    }
    return this.count;
  }
}

/**
 * Add two numbers.
 * @param a The first number.
 * @param b The second number.
 * @returns The sum.
 */
export function add(a: number, b: number): number {
  return a + b;
}

/**
 * Double a number.
 * @param n The number.
 * @returns Twice the number.
 */
export const double = (n: number): number => n * 2;

/**
 * Name a key-value pair.
 * @param pair The pair.
 * @returns Its name.
 */
export function nameOf<TKey extends string>(pair: Keyed<TKey>): TKey {
  return pair.key;
}

/**
 * Take a parameter, ignore it and give the one after it.
 * @param _unused The parameter that is ignored.
 * @param kept The parameter that is given back.
 * @returns The kept parameter.
 */
export function ignore(_unused: number, kept: number): number {
  return kept;
}

/**
 * Widen a number into text.
 * @param value The number.
 * @returns The text.
 */
export function widen(value: number): string;
/**
 * Narrow text into a number.
 * @param value The text.
 * @returns The number.
 */
export function widen(value: string): number;
/**
 * Convert between a number and its text.
 * @param value The number or the text.
 * @returns The text or the number.
 */
export function widen(value: number | string): number | string {
  return typeof value === 'number' ? String(value) : Number(value);
}

/**
 * Size a table.
 * @returns The table's size.
 */
export function sizeOf(): number {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any -- the table's cells are of any type on purpose
  const table: Record<string, any> = { [DEFAULT_X]: 1 };
  return Object.keys(table).length;
}

/**
 * Name a number's class; its cyclomatic complexity is exactly 15.
 * @param n The number.
 * @returns The class's name.
 */
export function classify(n: number): string {
  if (n === 1) {
    return 'one';
  }
  if (n === 2) {
    return 'two';
  }
  if (n === 3) {
    return 'three';
  }
  if (n === 4) {
    return 'four';
  }
  if (n === 5) {
    return 'five';
  }
  if (n === 6) {
    return 'six';
  }
  if (n === 7) {
    return 'seven';
  }
  if (n === 8) {
    return 'eight';
  }
  if (n === 9) {
    return 'nine';
  }
  if (n === 10) {
    return 'ten';
  }
  if (n === 11) {
    return 'eleven';
  }
  if (n === 12) {
    return 'twelve';
  }
  if (n === 13) {
    return 'thirteen';
  }
  if (n === 14) {
    return 'fourteen';
  }
  return 'many';
}

/**
 * Give a value the export list exports.
 * @returns The value.
 */
function listed(): number {
  return 7;
}

export { listed };
"""
CLEAN_TEST = f"{DIRECTORY}/src/clean.test.ts"
CLEAN_TEST_TEXT = """import { describe, expect, it } from 'vitest';
import {
  Colour,
  Counter,
  DEFAULT_X,
  ITEMS,
  MAX_ITEMS,
  add,
  classify,
  double,
  ignore,
  listed,
  nameOf,
  sizeOf,
  widen,
  type IpAddress,
  type Keyed,
} from './clean';

describe('clean', () => {
  it('adds, doubles and ignores', () => {
    expect(add(2, 3)).toBe(5);
    expect(double(4)).toBe(8);
    expect(ignore(0, 1)).toBe(1);
    expect(listed()).toBe(7);
  });

  it('holds its constants', () => {
    const address: IpAddress = '127.0.0.1';
    const colours: string[] = [Colour.CALM, Colour.WARN];
    expect([MAX_ITEMS, DEFAULT_X, ITEMS.length, address, colours]).toEqual([3, 'x', 13, '127.0.0.1', ['calm', 'warn']]);
  });

  it('names a pair by its key', () => {
    const pair: Keyed<'k'> = { key: 'k', name: 'n', max_items: 1 };
    expect(nameOf(pair)).toBe('k');
    expect(sizeOf()).toBe(1);
  });

  it('widens and narrows', () => {
    expect(widen(7)).toBe('7');
    expect(widen('7')).toBe(7);
  });

  it('counts up to its limit', () => {
    const counter = new Counter(1);
    expect([counter.next(), counter.next()]).toEqual([1, 1]);
  });

  it('classifies every number', () => {
    for (let n = 1; n <= 15; n += 1) {
      expect(classify(n)).not.toBe('');
    }
    expect(classify(15)).toBe('many');
  });
});
"""
CARD = f"{DIRECTORY}/src/Card.svelte"
CARD_TEXT = """<!-- @component A card showing a label and how many items it holds. -->
<script lang="ts">
  import { MAX_ITEMS } from './clean';

  interface Props {
    label: string;
    count: number;
  }

  const { label, count }: Props = $props();
  const shown = $derived(count > MAX_ITEMS ? `${String(MAX_ITEMS)}+` : String(count));
</script>

<p>{`${label}: ${shown}`}</p>
"""
CARD_TEST = f"{DIRECTORY}/src/Card.test.ts"
CARD_TEST_TEXT = """import { mount, unmount } from 'svelte';
import { describe, expect, it } from 'vitest';
import Card from './Card.svelte';

describe('Card', () => {
  it('shows a small count as it is', () => {
    const target = document.createElement('div');
    const card = mount(Card, { target, props: { label: 'a', count: 2 } });
    expect(target.textContent).toBe('a: 2');
    void unmount(card);
  });

  it('caps a large count', () => {
    const target = document.createElement('div');
    const card = mount(Card, { target, props: { label: 'b', count: 9 } });
    expect(target.textContent).toBe('b: 3+');
    void unmount(card);
  });
});
"""
SYSTEM_TEST = f"{SYSTEM_TESTS}/system.spec.ts"
SYSTEM_TEST_TEXT = """import { expect, it } from 'vitest';

it('the system tier runs', () => {
  expect(true).toBe(true);
});
"""


def pin() -> str:
    """Read the Node pin from wise-ci's root `mise.toml`, never retyped.

    Returns:
        The pinned version.
    """
    tools = tomllib.loads(ROOT_MISE.read_text(encoding="utf-8")).get("tools", {})
    assert NODE_PIN in tools, f"wise-ci's root mise.toml pins no {NODE_PIN}, which the TypeScript fixture reads"
    return str(tools[NODE_PIN])


def build(repo: FixtureRepo) -> None:
    """Write the valid TypeScript project into `tssrc/` and the root `.prettierrc.json`, declare the pin and location.

    Args:
        repo: The repository to write into.
    """
    repo.declare_pin(NODE_PIN, pin())
    repo.declare_system(SYSTEM_TESTS)
    floor = json.loads(FLOOR_FILE.read_text(encoding="utf-8"))
    repo.write(PRETTIERRC, json.dumps(floor, indent=2) + "\n")
    repo.write(GITIGNORE, GITIGNORE_TEXT)
    repo.write(JUSTFILE, JUSTFILE_TEXT)
    repo.write(PACKAGE_JSON, (LOCK_DIRECTORY / "package.json").read_text(encoding="utf-8"))
    repo.write(PACKAGE_LOCK, (LOCK_DIRECTORY / "package-lock.json").read_text(encoding="utf-8"))
    repo.write(TSCONFIG, TSCONFIG_TEXT)
    repo.write(VITEST_CONFIG, VITEST_CONFIG_TEXT)
    repo.write(CLEAN, CLEAN_TEXT)
    repo.write(CLEAN_TEST, CLEAN_TEST_TEXT)
    repo.write(CARD, CARD_TEXT)
    repo.write(CARD_TEST, CARD_TEST_TEXT)
    repo.write(SYSTEM_TEST, SYSTEM_TEST_TEXT)


def assert_toolchain() -> None:
    """Assert `node` is the one the root `mise.toml` pins and `npm` is on `PATH`.

    Raises:
        AssertionError: In one sentence naming the tool, the version expected and the version found.
    """
    banner = subprocess.run(["node", "--version"], capture_output=True, text=True, check=False).stdout.strip()
    assert banner == f"v{pin()}", f"node: expected v{pin()} from the root mise.toml, found {banner or 'none'}"
    assert shutil.which("npm") is not None, "npm: expected on PATH beside the pinned node, found none"
