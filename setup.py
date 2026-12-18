from setuptools import Distribution, setup

try:
    from setuptools.command.bdist_wheel import bdist_wheel as _bdist_wheel
except ImportError:
    try:
        from wheel.bdist_wheel import bdist_wheel as _bdist_wheel
    except ImportError:
        _bdist_wheel = None


class _BinaryDistribution(Distribution):
    """Mark distribution as platform-specific so bundled DLLs stay at wheel root."""

    def has_ext_modules(self):
        return True


cmdclass = {}
if _bdist_wheel is not None:
    class _Win64BdistWheel(_bdist_wheel):
        """Tag wheels as py3-none-win_amd64 since the package bundles Windows x64 DLLs."""

        def get_tag(self):
            return ("py3", "none", "win_amd64")

    cmdclass["bdist_wheel"] = _Win64BdistWheel

# Configuration is in pyproject.toml
setup(distclass=_BinaryDistribution, cmdclass=cmdclass)
