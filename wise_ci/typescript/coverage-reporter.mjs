/**
 * A Vitest reporter that completes the coverage Vitest judges: it holds Vitest to the files the check names, adds the
 * Istanbul files Playwright's tests left, and counts a Svelte file only as compiled for a browser, since the form for a
 * server leaves out event handlers and effects.
 */
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';

const folder = process.env.ISTANBUL_TEMP_DIR;
const svelte = /\.svelte(\.[jt]s)?$/;

export default class {
  onInit(vitest) {
    this.vitest = vitest;
  }

  onTestRunStart() {
    const provider = this.vitest.coverageProvider;
    const names = folder ? readdirSync(folder) : [];
    const pages = names.map((name) => JSON.parse(readFileSync(join(folder, name), 'utf8')));
    if (folder && !pages.some((page) => Object.keys(page).length)) {
      throw new Error('The Playwright tests left no coverage in ISTANBUL_TEMP_DIR.');
    }
    // Vitest matches a glob from its own root and never counts what it takes for a test, setup or configuration file.
    // The check names each file by its escaped full path, to which Vitest 5 may add `/**`.
    if (!provider.isIncluded) throw new Error("Vitest's coverage provider has no isIncluded.");
    const paths = provider.options.include.map((glob) => glob.replace(/\/\*\*$/, '').replace(/\\(.)/g, '$1'));
    const counted = new Set(paths);
    provider.isIncluded = (file) => counted.has(file.split('?')[0]);
    provider.options.exclude = [];
    const { client } = this.vitest.getRootProject().vite.environments;
    const uncovered = provider.createUncoveredFileTransformer.bind(provider);
    provider.createUncoveredFileTransformer = (vitest) => {
      const transform = uncovered(vitest);
      return (file) => (svelte.test(file.split('?')[0]) ? client.transformRequest(file) : transform(file));
    };
    const read = provider.readCoverageFiles.bind(provider);
    // Vitest names the environment a report came from only in `onFinished`, so reports are held until then. One that
    // Vite does not list, hence the `?.`, is a browser's, and its reports are kept whole.
    provider.readCoverageFiles = async (hooks) => {
      let held = [];
      await read({
        ...hooks,
        onFileRead: (report) => held.push(report),
        onFinished: async (project, environment) => {
          const server = project.vite.environments[environment]?.config.consumer === 'server';
          for (const report of held) {
            hooks.onFileRead(
              Object.fromEntries(Object.entries(report).filter(([file]) => !(server && svelte.test(file)))),
            );
          }
          held = [];
          await hooks.onFinished(project, environment);
        },
      });
      pages.forEach((page) => hooks.onFileRead(page));
      await hooks.onFinished(this.vitest.getRootProject(), 'playwright');
    };
  }
}
