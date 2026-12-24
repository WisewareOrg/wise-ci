/**
 * Reports a name exported only through an export list whose local declaration has no JSDoc comment before it.
 *
 * `jsdoc/require-jsdoc` reports every `export <declaration>` form and none of the export-list forms, so this rule
 * covers the list: each `export { name }` or `export type { name }` with no source whose specifier resolves to a local
 * declaration. An import binding is another module's declaration and is skipped.
 */

const DECLARATIONS = new Set([
  'ClassDeclaration',
  'FunctionDeclaration',
  'TSDeclareFunction',
  'TSEnumDeclaration',
  'TSInterfaceDeclaration',
  'TSTypeAliasDeclaration',
  'VariableDeclaration',
]);

/**
 * Names the local declarations of a program.
 *
 * @param {import('estree').Program} program The program.
 * @returns {Map<string, import('estree').Node>} Each declared name to the statement that declares it.
 */
function declared(program) {
  const found = new Map();
  for (const statement of program.body) {
    if (!DECLARATIONS.has(statement.type)) {
      continue;
    }
    if (statement.type === 'VariableDeclaration') {
      for (const declarator of statement.declarations) {
        if (declarator.id.type === 'Identifier') {
          found.set(declarator.id.name, statement);
        }
      }
    } else if (statement.id) {
      found.set(statement.id.name, statement);
    }
  }
  return found;
}

export default {
  meta: {
    type: 'suggestion',
    docs: { description: 'Require a JSDoc comment on a declaration exported through an export list.' },
    schema: [],
    messages: { missing: "'{{name}}' is exported through a list and its declaration has no JSDoc comment." },
  },
  create(context) {
    const { sourceCode } = context;
    let locals = new Map();
    return {
      Program(program) {
        locals = declared(program);
      },
      ExportNamedDeclaration(node) {
        if (node.declaration || node.source) {
          return;
        }
        for (const specifier of node.specifiers) {
          const statement = locals.get(specifier.local.name);
          if (statement === undefined) {
            continue;
          }
          const before = sourceCode.getCommentsBefore(statement).at(-1);
          if (before?.type !== 'Block' || !before.value.startsWith('*')) {
            context.report({ node: specifier, messageId: 'missing', data: { name: specifier.local.name } });
          }
        }
      },
    };
  },
};
