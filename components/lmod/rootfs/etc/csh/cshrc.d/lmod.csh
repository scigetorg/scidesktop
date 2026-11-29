# Lmod in csh and tcsh. /etc/csh.cshrc sources this for every shell, so each
# gets the module and ml aliases, which child shells do not inherit. Like
# /etc/profile.d/z01_lmod_modulepath.sh for bash, login and interactive shells
# also add the module folders components name (/opt/scidesktop/module-dirs).
source /etc/profile.d/z00_lmod.csh
if ( ! $?LMOD_AVAIL_EXTENSIONS ) setenv LMOD_AVAIL_EXTENSIONS no
if ( ( $?loginsh || $?prompt ) && -x /opt/scidesktop/module-dirs ) then
    set _lmod_modulepath = "`/bin/sh -c '. /etc/profile.d/z01_lmod_modulepath.sh && printenv MODULEPATH'`"
    if ( "$_lmod_modulepath" != "" ) setenv MODULEPATH "$_lmod_modulepath"
    unset _lmod_modulepath
endif
