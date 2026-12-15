ERR_ENCODING: cp1251 decode failure on Windows subprocess -> FIX: Always pass encoding="utf-8", errors="replace"
ERR_PATH_TRAVERSAL: str(target).startswith(str(repo_root)) bypass -> FIX: Use target.is_relative_to(repo_root)
ERR_SQL_SPLIT: body.split(",") breaks DECIMAL(10, 2) -> FIX: Split SQL columns with parenthesis depth tracking
