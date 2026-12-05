#!/usr/bin/env python3
"""Checkout unit tests for components/jupyterlab-myst/patch_jupyterlab_myst.py."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
PATCHER_PATH = ROOT / "components" / "jupyterlab-myst" / "patch_jupyterlab_myst.py"

UPSTREAM_WIDGET_TSX = """import { IRenderMime } from '@jupyterlab/rendermime-interfaces';
import { ISignal, Signal } from '@lumino/signaling';
import { FrontmatterBlock } from '@myst-theme/frontmatter';
import { ISanitizer, VDomModel, VDomRenderer } from '@jupyterlab/apputils';
import { IRenderMimeRegistry } from '@jupyterlab/rendermime';
import { References } from 'myst-common';
import type { FrontmatterParts } from 'myst-common';
import type { SiteAction, SiteExport } from 'myst-config';
import { PageFrontmatter } from 'myst-frontmatter';
import { SourceFileKind } from 'myst-spec-ext';
import {
  ArticleProvider,
  TabStateProvider,
  Theme,
  ThemeProvider
} from '@myst-theme/providers';
import { MyST } from 'myst-to-react';
import React from 'react';
import {
  UserExpressionsProvider,
  ITaskItemChange,
  ITaskItemController,
  TaskItemControllerProvider,
  SanitizerProvider
} from './providers';
import { renderers } from './renderers';
import { IUserExpressionMetadata } from './userExpressions';
import { linkFactory } from './transforms';

type Frontmatter = Omit<PageFrontmatter, 'parts' | 'downloads'> & {
  parts?: FrontmatterParts;
  downloads?: SiteAction[];
  exports?: SiteExport[];
};

export class MySTWidget extends VDomRenderer<any> {
  private _trusted?: boolean = false;
  set trusted(value: boolean | undefined) {
    this._trusted = value;
    this.update();
  }

  protected render(): React.JSX.Element {
    const { references, frontmatter, mdast, expressions } = this.model;

    return (
      <TaskItemControllerProvider controller={this._taskItemController}>
        <ThemeProvider
          theme={getJupyterTheme()}
          Link={linkFactory(this._resolver, this._linkHandler)}
          renderers={renderers}
          setTheme={setTheme}
        >
          <SanitizerProvider sanitizer={this._sanitizer}>
            <UserExpressionsProvider
              expressions={expressions}
              rendermime={this._rendermime}
              trusted={this._trusted}
            >
              <TabStateProvider>
                <ArticleProvider
                  kind={SourceFileKind.Article}
                  references={references}
                  frontmatter={frontmatter}
                >
                  {frontmatter && (
                    <FrontmatterBlock frontmatter={frontmatter} />
                  )}
                  <MyST ast={mdast}></MyST>
                </ArticleProvider>
              </TabStateProvider>
            </UserExpressionsProvider>
          </SanitizerProvider>
        </ThemeProvider>
      </TaskItemControllerProvider>
    );
  }
}
"""

UPSTREAM_RENDERERS_TSX = """import { DEFAULT_RENDERERS } from 'myst-to-react';
import { MermaidNodeRenderer } from '@myst-theme/diagrams';
import { mergeRenderers } from '@myst-theme/providers';
import type { NodeRenderers } from '@myst-theme/providers';
import { InlineExpression, ListItem } from './components';
import { useSanitizer } from './providers';

const labRenderers: NodeRenderers = {
  mermaid: MermaidNodeRenderer,
};

export const renderers = mergeRenderers([DEFAULT_RENDERERS, labRenderers]);
"""

UPSTREAM_LINKS_TSX = """import React from 'react';

export const linkFactory = (resolver: any, linkHandler: any) =>
  (props: any): JSX.Element => {
    const ref = React.useRef<HTMLAnchorElement>(null);
    const { to: url } = props;
    React.useEffect(() => {
      if (!ref || !ref.current || !resolver) {
        return;
      }
      handleAnchor(ref.current, resolver, linkHandler);
    }, [ref, url]);
    return (
      <a href={url} ref={ref} className={props.className}>
        {props.children}
      </a>
    );
  };
"""

UPSTREAM_INDEX_TS = """import { mystMarkdownRendererFactory } from './mime';

const executorPlugin = {
  id: 'jupyterlab-myst:executor',
  activate: (app: JupyterFrontEnd, tracker: INotebookTracker) => {
    console.log('Using jupyterlab-myst:executor');
  }
};
"""


def load_patcher():
    spec = importlib.util.spec_from_file_location("patch_jupyterlab_myst", PATCHER_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def seed_upstream_tree(root: Path) -> Path:
    src = root / "src"
    (src / "transforms").mkdir(parents=True)
    (src / "widget.tsx").write_text(UPSTREAM_WIDGET_TSX, encoding="utf-8")
    (src / "renderers.tsx").write_text(UPSTREAM_RENDERERS_TSX, encoding="utf-8")
    (src / "transforms" / "links.tsx").write_text(UPSTREAM_LINKS_TSX, encoding="utf-8")
    (src / "index.ts").write_text(UPSTREAM_INDEX_TS, encoding="utf-8")
    return root


class PatchJupyterlabMystTests(unittest.TestCase):
    def test_patch_applies_cleanly_and_is_idempotent(self) -> None:
        patcher = load_patcher()
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = seed_upstream_tree(Path(tmp) / "myst")
            self.assertTrue(patcher.patch_source_tree(repo_dir))
            self.assertFalse(patcher.patch_source_tree(repo_dir))

            src = repo_dir / "src"
            self.assertTrue((src / "frontmatter.tsx").is_file())
            self.assertTrue((src / "navigation.ts").is_file())
            self.assertIn("getDisplayFrontmatter(frontmatter)", (src / "widget.tsx").read_text(encoding="utf-8"))
            self.assertIn("'data-jupyter-id': jupyterId", (src / "renderers.tsx").read_text(encoding="utf-8"))
            self.assertIn("registerNotebookTracker(tracker);", (src / "index.ts").read_text(encoding="utf-8"))
            self.assertIn("target={isFragmentLink ? '_self' : undefined}", (src / "transforms" / "links.tsx").read_text(encoding="utf-8"))
            self.assertIn("watchTargetAlignment(", (src / "navigation.ts").read_text(encoding="utf-8"))

    def test_patch_refuses_upstream_pr301_frontmatter_file(self) -> None:
        patcher = load_patcher()
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = seed_upstream_tree(Path(tmp) / "myst")
            (repo_dir / "src" / "frontmatter.ts").write_text(
                "export function getDisplayFrontmatter() {}\n", encoding="utf-8"
            )
            with self.assertRaisesRegex(ValueError, "retire the PR #301 backport"):
                patcher.patch_source_tree(repo_dir)
            self.assertFalse((repo_dir / "src" / "navigation.ts").exists())
            self.assertEqual((repo_dir / "src" / "widget.tsx").read_text(encoding="utf-8"), UPSTREAM_WIDGET_TSX)

    def test_patch_fails_atomically_on_anchor_drift(self) -> None:
        patcher = load_patcher()
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = seed_upstream_tree(Path(tmp) / "myst")
            (repo_dir / "src" / "index.ts").write_text("// upstream changed\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "index.ts"):
                patcher.patch_source_tree(repo_dir)
            self.assertFalse((repo_dir / "src" / "frontmatter.tsx").exists())
            self.assertFalse((repo_dir / "src" / "navigation.ts").exists())
            self.assertEqual((repo_dir / "src" / "widget.tsx").read_text(encoding="utf-8"), UPSTREAM_WIDGET_TSX)

    def test_generated_navigation_ts_behavior(self) -> None:
        patcher = load_patcher()
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = seed_upstream_tree(Path(tmp) / "myst")
            self.assertTrue(patcher.patch_source_tree(repo_dir))
            result = subprocess.run(
                ["node", str(ROOT / "test" / "myst_navigation_test.mjs"), str(repo_dir / "src")],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
