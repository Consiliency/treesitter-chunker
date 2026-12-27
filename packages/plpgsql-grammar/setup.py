import os

from setuptools import Extension, setup


setup(
    ext_modules=[
        Extension(
            "treesitter_chunker_plpgsql_grammar._binding",
            sources=[
                "src/binding.c",
                "grammar/plpgsql/src/parser.c",
                "grammar/plpgsql/src/scanner.c",
            ],
            include_dirs=["grammar/plpgsql/src"],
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
