// Shared browser-script realm for Node contract tests. Scripts run in one isolated context.
const vm = require('node:vm');

function browserContext(globals) {
    const context = vm.createContext(globals);
    Object.defineProperty(context, 'evaluate', {
        enumerable: false,
        value(source, filename = 'browser-eval.js') {
            const label = typeof filename === 'string' ? filename : 'browser-script.js';
            return new vm.Script(String(source), {filename: label}).runInContext(context);
        },
    });
    return context;
}

module.exports = {browserContext};
