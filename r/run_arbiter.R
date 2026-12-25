#!/usr/bin/env Rscript
# 用法：Rscript run_arbiter.R in.csv params.json out.json
# in.csv 需含列 y, T, Batch, Cage；params.json 可含 wild_interval, max_enum。
args <- commandArgs(trailingOnly = TRUE)
stopifnot(length(args) == 3L)
here <- dirname(sub("^--file=", "", grep("^--file=", commandArgs(FALSE), value = TRUE)[1]))
lib <- Sys.getenv("TRUSTCHAIN_RLIB", "")
if (nzchar(lib) && dir.exists(lib)) .libPaths(c(lib, .libPaths()))
suppressPackageStartupMessages({ stopifnot(requireNamespace("jsonlite", quietly = TRUE),
                                           requireNamespace("lmerTest", quietly = TRUE)) })
source(file.path(here, "arbiter_core.R"))
d <- read.csv(args[1], check.names = FALSE, fileEncoding = "UTF-8")
params <- jsonlite::fromJSON(args[2])
res <- arbitrate(d, wild_interval = isTRUE(params$wild_interval),
                 max_enum = if (is.null(params$max_enum)) 14L else as.integer(params$max_enum))
versions <- list(R = R.version.string, lmerTest = as.character(packageVersion("lmerTest")),
                 lme4 = as.character(packageVersion("lme4")),
                 clubSandwich = if (requireNamespace("clubSandwich", quietly = TRUE))
                   as.character(packageVersion("clubSandwich")) else NA)
writeLines(jsonlite::toJSON(list(methods = res$methods, mixed = res$mixed, versions = versions),
                            auto_unbox = TRUE, na = "null", digits = NA), args[3])
