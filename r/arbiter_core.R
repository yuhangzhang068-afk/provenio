# arbiter_core.R：设计感知的模型仲裁内核。
#
# 来源与致谢：以下数学实现（聚类稳健 CR1、受限野生簇自助法的 Rademacher 全枚举、lmerTest 混合模型与诊断）
# 由一段课题内的 R 重拟合脚本通用化而来（已与 statsmodels、lmerTest 多方核对）。这里不重新发明算法，
# 只把“用哪几种口径、怎样并列报告、怎样诊断”做成通用、可测试的内核。
#
# 约定：d 是 data.frame，含 y（结局）、T（0/1 处理）、Batch（因子，可只有一个水平）、Cage（因子，推断单位）。

has_batch <- function(d) nlevels(droplevels(d$Batch)) > 1L

fixed_formula <- function(d) if (has_batch(d)) y ~ T + Batch else y ~ T
design_matrix <- function(d) if (has_batch(d)) model.matrix(~ T + Batch, d) else model.matrix(~ T, d)
nuisance_matrix <- function(d) if (has_batch(d)) model.matrix(~ Batch, d) else model.matrix(~ 1, d)

lm_result <- function(fit, term = "T") {
  ci <- confint(fit, term)
  c(beta = coef(fit)[[term]], se = coef(summary(fit))[term, "Std. Error"],
    lo = ci[1], hi = ci[2], p = coef(summary(fit))[term, "Pr(>|t|)"], df = df.residual(fit))
}

batch_z <- function(d) {
  d$y <- if (has_batch(d)) ave(d$y, d$Batch, FUN = function(v) as.numeric(scale(v)))
         else as.numeric(scale(d$y))
  stopifnot(all(is.finite(d$y)))
  d
}

cluster_design <- function(d) {
  x <- design_matrix(d)
  g <- droplevels(factor(d$Cage))
  stopifnot(qr(x)$rank == ncol(x), nlevels(g) >= 2L)
  bread <- solve(crossprod(x))
  coefficient_map <- bread %*% t(x)
  treatment_weights <- coefficient_map["T", ]
  cluster_map <- t(model.matrix(~ g - 1))
  g_count <- nlevels(g)
  correction <- (g_count / (g_count - 1)) * ((nrow(x) - 1) / (nrow(x) - ncol(x)))
  list(x = x, g = g, coefficient_map = coefficient_map,
       cluster_weights = sweep(cluster_map, 2, treatment_weights, "*"),
       correction = correction, df = g_count - 1)
}

cluster_stats <- function(design, outcomes) {
  estimates <- design$coefficient_map %*% outcomes
  residual <- outcomes - design$x %*% estimates
  cluster_scores <- design$cluster_weights %*% residual
  se <- sqrt(colSums(cluster_scores^2) * design$correction)
  list(beta = unname(estimates["T", ]), se = se)
}

cr1_result <- function(design, y) {
  e <- cluster_stats(design, matrix(y))
  margin <- qt(.975, design$df) * e$se
  c(beta = e$beta, se = e$se, lo = e$beta - margin, hi = e$beta + margin,
    p = 2 * pt(-abs(e$beta / e$se), design$df), df = design$df)
}

# 受限野生簇自助（Rademacher 符号）。簇数不超过 max_enum 时全枚举，更多时随机抽 n_boot 组符号。
wild_test <- function(d, design, interval = FALSE, max_enum = 14L, n_boot = 9999L, seed = 1L) {
  g_count <- nlevels(design$g)
  if (g_count <= max_enum) {
    signs <- as.matrix(expand.grid(rep(list(c(-1, 1)), g_count)))
  } else {
    set.seed(seed)
    signs <- matrix(sample(c(-1, 1), n_boot * g_count, replace = TRUE), ncol = g_count)
  }
  observation_weights <- t(signs[, as.integer(design$g), drop = FALSE])
  nuisance <- nuisance_matrix(d)
  projected_residual <- function(y) qr.resid(qr(nuisance), y)
  make_samples <- function(y) {
    resid <- projected_residual(y)
    (y - resid) + resid * observation_weights
  }
  unshifted <- make_samples(d$y)
  shift <- make_samples(d$T)
  observed <- cluster_stats(design, matrix(d$y))
  p_at <- function(null) {
    simulated <- cluster_stats(design, unshifted - null * shift)
    observed_t <- (observed$beta - null) / observed$se
    t_values <- simulated$beta / simulated$se
    stopifnot(all(is.finite(t_values)), is.finite(observed_t))
    mean(abs(t_values) >= abs(observed_t) - 1e-12)
  }
  limits <- c(NA_real_, NA_real_)
  if (interval) {
    b <- observed$beta
    grid <- seq(b - 12 * observed$se, b + 12 * observed$se, length.out = 257L)
    accepted <- vapply(grid, function(x) p_at(x) >= .05, logical(1))
    changes <- which(diff(accepted) != 0L)
    if (length(changes) == 2L && !accepted[1] && !tail(accepted, 1) && p_at(b) == 1) {
      boundary <- function(i) {
        low <- grid[i]; high <- grid[i + 1L]
        for (step in seq_len(35L)) {
          middle <- (low + high) / 2
          if ((p_at(middle) >= .05) == accepted[i]) low <- middle else high <- middle
        }
        (low + high) / 2
      }
      limits <- vapply(changes, boundary, numeric(1))
    }
  }
  c(beta = observed$beta, se = NA_real_, lo = limits[1], hi = limits[2],
    p = p_at(0), df = NA_real_, sign_patterns = nrow(signs))
}

mixed_result <- function(d, term = "T") {
  issues <- character()
  fit <- withCallingHandlers(
    lmerTest::lmer(fixed_formula_mixed(d), d, REML = TRUE),
    warning = function(w) { issues <<- c(issues, conditionMessage(w)); invokeRestart("muffleWarning") },
    message = function(m) invokeRestart("muffleMessage"))
  co <- coef(summary(fit, ddf = "Satterthwaite"))[term, ]
  cage_var <- as.numeric(lme4::VarCorr(fit)$Cage[1])
  icc <- cage_var / (cage_var + sigma(fit)^2)
  singular <- lme4::isSingular(fit, tol = 1e-4)
  margin <- qt(.975, co[["df"]]) * co[["Std. Error"]]
  notes <- as.character(fit@optinfo$conv$lme4$messages)
  convergence_issue <- notes[!startsWith(notes, "boundary (singular)")]
  converged <- isTRUE(fit@optinfo$conv$opt == 0L) && !length(convergence_issue) && !length(issues)
  data.frame(beta = co[["Estimate"]], se = co[["Std. Error"]],
             lo = co[["Estimate"]] - margin, hi = co[["Estimate"]] + margin,
             p = co[["Pr(>|t|)"]], df = co[["df"]], cage_variance = cage_var, icc = icc,
             singular = singular, converged = converged,
             diagnostics = paste(unique(c(notes, issues)), collapse = " | "))
}
fixed_formula_mixed <- function(d) if (has_batch(d)) y ~ T + Batch + (1 | Cage) else y ~ T + (1 | Cage)

# CR2（Bell-McCaffrey）+ Satterthwaite：仅当 clubSandwich 可用时给出
cr2_result <- function(d) {
  if (!requireNamespace("clubSandwich", quietly = TRUE)) return(NULL)
  fit <- lm(fixed_formula(d), d)
  vc <- clubSandwich::vcovCR(fit, cluster = d$Cage, type = "CR2")
  ct <- clubSandwich::coef_test(fit, vcov = vc, test = "Satterthwaite", coefs = "T")
  se <- ct$SE[1]; beta <- ct$beta[1]; df <- ct$df_Satt[1]
  margin <- qt(.975, df) * se
  c(beta = beta, se = se, lo = beta - margin, hi = beta + margin, p = ct$p_Satt[1], df = df)
}

as_row <- function(model, v, sign_patterns = NA_real_) {
  v <- as.list(v)
  data.frame(model = model, beta = v$beta, se = v$se, lo = v$lo, hi = v$hi, p = v$p,
             df = v$df, sign_patterns = sign_patterns, stringsAsFactors = FALSE)
}

# 仲裁：对同一检验并列给出各口径。返回 list(methods = data.frame, mixed = data.frame)
arbitrate <- function(d, wild_interval = FALSE, max_enum = 14L) {
  stopifnot(all(c("y", "T", "Batch", "Cage") %in% names(d)))
  d$Batch <- droplevels(factor(d$Batch)); d$Cage <- droplevels(factor(d$Cage))
  d <- droplevels(d[is.finite(d$y), ])
  stopifnot(length(unique(d$T)) == 2L)
  fit_raw <- lm(fixed_formula(d), d)
  z <- batch_z(d)
  fit_z <- lm(fixed_formula(z), z)
  cr <- cluster_design(z)
  raw_r <- lm_result(fit_raw)
  sd_r <- raw_r; sd_r[c("beta", "se", "lo", "hi")] <- raw_r[c("beta", "se", "lo", "hi")] / sigma(fit_raw)
  rows <- list(
    as_row("OLS_raw", raw_r),
    as_row("OLS_residual_SD", sd_r),
    as_row("OLS_within_batch_z", lm_result(fit_z)),
    as_row("CR1_within_batch_z", cr1_result(cr, z$y)))
  w <- wild_test(z, cr, wild_interval, max_enum = max_enum)
  rows[[length(rows) + 1L]] <- as_row("restricted_wild_CR1", w[c("beta", "se", "lo", "hi", "p", "df")], w[["sign_patterns"]])
  cr2 <- cr2_result(d)
  if (!is.null(cr2)) rows[[length(rows) + 1L]] <- as_row("CR2_raw", cr2)
  mixed <- mixed_result(z)
  rows[[length(rows) + 1L]] <- as_row("lmerTest_within_batch_z", unlist(mixed[c("beta", "se", "lo", "hi", "p", "df")]))
  methods <- do.call(rbind, rows)
  methods$n <- nrow(d); methods$n_clusters <- nlevels(d$Cage)
  list(methods = methods, mixed = cbind(n = nrow(d), n_clusters = nlevels(d$Cage), mixed))
}
