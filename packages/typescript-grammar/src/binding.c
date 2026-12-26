#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include "tree_sitter/parser.h"

extern const TSLanguage *tree_sitter_typescript(void);
extern const TSLanguage *tree_sitter_tsx(void);

static PyObject *language_typescript(PyObject *self, PyObject *unused) {
    return PyCapsule_New((void *)tree_sitter_typescript(), "tree_sitter.Language", NULL);
}

static PyObject *language_tsx(PyObject *self, PyObject *unused) {
    return PyCapsule_New((void *)tree_sitter_tsx(), "tree_sitter.Language", NULL);
}

static PyMethodDef methods[] = {
    {"language_typescript", language_typescript, METH_NOARGS,
     "Return the pinned TypeScript grammar capsule."},
    {"language_tsx", language_tsx, METH_NOARGS, "Return the pinned TSX grammar capsule."},
    {NULL, NULL, 0, NULL},
};

static struct PyModuleDef module = {
    PyModuleDef_HEAD_INIT,
    "_binding",
    NULL,
    -1,
    methods,
};

PyMODINIT_FUNC PyInit__binding(void) {
    return PyModule_Create(&module);
}
