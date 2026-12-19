@echo off
rem Runs the LG TV ambient screen in a minimized window.
cd /d "%~dp0"
start "LG TV ambient" /min python ambient.py
