import os

from setuptools import Extension, setup


setup(
    ext_modules=[
        Extension(
            "treesitter_chunker_typescript_grammar._binding",
            sources=[
                "src/binding.c",
                "grammar/typescript/src/parser.c",
                "grammar/typescript/src/scanner.c",
                "grammar/tsx/src/parser.c",
                "grammar/tsx/src/scanner.c",
            ],
            depends=["grammar/common/scanner.h"],
            include_dirs=["grammar/typescript/src"],
            define_macros=[
                ("Py_LIMITED_API", "0x030E0000"),
                ("TREE_SITTER_HIDE_SYMBOLS", "1"),
            ],
            extra_compile_args=["-fvisibility=hidden"] if os.name != "nt" else [],
            py_limited_api=True,
        )
    ],
    options={"bdist_wheel": {"py_limited_api": "cp314"}},
)
