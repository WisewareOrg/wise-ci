/**
 * Reports an exported signature that names a type its own file declares and does not export.
 *
 * A caller cannot name such a type, which the Google TypeScript guide's exported-API rule forbids. A type counts as
 * exported when its declaration is exported or an export list names it; an imported type is another module's.
 */

const TYPES = new Set(['ClassDeclaration', 'TSEnumDeclaration', 'TSInterfaceDeclaration', 'TSTypeAliasDeclaration']);
const SIGNATURE_KEYS = ['typeParameters', 'params', 'returnType'];

/**
 * Visits a node and every node below it.
 *
 * @param {object} node The node.
 * @param {(node: object) => void} visit Called for each node.
 */
function walk(node, visit) {
  if (node === null || typeof node !== 'object') {
    return;
  }
  if (Array.isArray(node)) {
    for (const each of node) {
      walk(each, visit);
    }
    return;
  }
  if (typeof node.type !== 'string') {
    return;
  }
  visit(node);
  for (const [key, value] of Object.entries(node)) {
    if (key !== 'parent') {
      walk(value, visit);
    }
  }
}

/**
 * Lists the parts of an exported declaration that make up its signature.
 *
 * @param {object} declaration The declaration an `export` holds.
 * @returns {object[]} The nodes to search for type references.
 */
function signature(declaration) {
  if (declaration.type === 'FunctionDeclaration' || declaration.type === 'TSDeclareFunction') {
    return SIGNATURE_KEYS.map((key) => declaration[key]);
  }
  if (declaration.type === 'TSInterfaceDeclaration') {
    return [declaration.typeParameters, declaration.extends, declaration.body];
  }
  if (declaration.type === 'TSTypeAliasDeclaration') {
    return [declaration.typeParameters, declaration.typeAnnotation];
  }
  if (declaration.type === 'ClassDeclaration') {
    return [declaration.typeParameters, declaration.superTypeArguments, declaration.implements, declaration.body];
  }
  return [];
}

export default {
  meta: {
    type: 'problem',
    docs: { description: 'Require a type named by an exported signature to be exported.' },
    schema: [],
    messages: { unexported: "'{{name}}' is named by an exported signature and is not exported." },
  },
  create(context) {
    return {
      Program(program) {
        const local = new Set();
        const exported = new Set();
        const declarations = [];
        for (const statement of program.body) {
          if (TYPES.has(statement.type)) {
            local.add(statement.id.name);
          } else if (statement.type === 'ExportNamedDeclaration') {
            if (statement.declaration) {
              declarations.push(statement.declaration);
              if (TYPES.has(statement.declaration.type)) {
                exported.add(statement.declaration.id.name);
              }
            } else if (!statement.source) {
              for (const specifier of statement.specifiers) {
                exported.add(specifier.local.name);
              }
            }
          }
        }
        for (const declaration of declarations) {
          walk(signature(declaration), (node) => {
            if (node.type === 'TSTypeReference' && node.typeName.type === 'Identifier') {
              const { name } = node.typeName;
              if (local.has(name) && !exported.has(name)) {
                context.report({ node, messageId: 'unexported', data: { name } });
              }
            }
          });
        }
      },
    };
  },
};
