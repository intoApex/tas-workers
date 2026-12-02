"""Strategy Lab compatibility layer (2026-12-02). Loaded by Python before Freqtrade starts.

Some frozen community strategy files call names that newer libraries removed: numpy.NAN and friends (numpy 2) and
fillna(method=...) (pandas 3). 15 strategies stopped with errors for that reason alone (Obelisk, ichi, the
CombinedBinHClucAndMAD and CombinedBinHAndClucV8XH variants). This puts those names back with their old meaning.

2026-12-03: Freqtrade 2026.10 skips any file whose text lacks "class Name(" before it imports it, so a class written
"class multi_tf (IStrategy)", with a space before the bracket, is never found ("Impossible to load Strategy"). Four
strategies stopped for that alone (multi_tf, BB_RPB_3c_dca, BB_RTR_dca, StarRise_dca). When Freqtrade's own search
finds nothing, this searches again with the space allowed. Since 2026-12-03 the leverage board loads this file too
(ConsensusShort stopped on numpy.NAN there); it changes nothing for code that runs without it, the AI league's included.

The strategy files are not touched: their SHA-256 stays what it was on the day they were added.
"""
try:
    import numpy as _np
    for _name, _value in (("NAN", _np.nan), ("NaN", _np.nan), ("Inf", _np.inf), ("PINF", _np.inf), ("NINF", -_np.inf)):
        if not hasattr(_np, _name):
            setattr(_np, _name, _value)
except Exception:
    pass

try:
    import pandas as _pd
    from pandas.core.generic import NDFrame as _NDFrame

    def _wrap(orig):
        def fillna(self, value=None, *args, method=None, **kwargs):
            if method is None:
                return orig(self, value, *args, **kwargs)
            fill = {"ffill": self.ffill, "pad": self.ffill, "bfill": self.bfill, "backfill": self.bfill}.get(method)
            if fill is None:
                return orig(self, value, *args, method=method, **kwargs)
            return fill(**{k: v for k, v in kwargs.items() if k in ("axis", "inplace", "limit")})
        fillna.__doc__ = orig.__doc__
        fillna._tas_compat = True
        return fillna

    for _cls in (_NDFrame, _pd.DataFrame, _pd.Series):
        if "fillna" in _cls.__dict__ and not getattr(_cls.__dict__["fillna"], "_tas_compat", False):
            setattr(_cls, "fillna", _wrap(_cls.__dict__["fillna"]))
except Exception:
    pass

try:
    import re as _re
    from freqtrade.resolvers.iresolver import IResolver as _IResolver

    _orig_search = _IResolver.__dict__["_search_object"].__func__

    def _search_object(cls, directory, *, object_name, add_source=False):
        found = _orig_search(cls, directory, object_name=object_name, add_source=add_source)
        if found[0] is not None or not object_name:
            return found
        pat = _re.compile(r"class\s+" + _re.escape(object_name) + r"\s*\(")
        for entry in sorted(directory.iterdir()):
            if entry.suffix != ".py" or (entry.is_symlink() and not entry.is_file()):
                continue
            try:
                if not pat.search(entry.read_text(encoding="utf-8")):
                    continue
            except Exception:
                continue
            obj = next(cls._get_valid_object(entry.resolve(), object_name), None)
            if obj:
                obj[0].__file__ = str(entry)
                if add_source:
                    obj[0].__source__ = obj[1]
                return (obj[0], entry.resolve())
        return found

    if not getattr(_orig_search, "_tas_compat", False):
        _search_object._tas_compat = True
        _IResolver._search_object = classmethod(_search_object)
except Exception:
    pass
