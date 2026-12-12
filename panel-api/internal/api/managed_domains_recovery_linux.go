//go:build linux && phase1_auth

package api

import (
	"context"
	"errors"
	"log"
	"os"
	"path/filepath"
	"time"
)

// RunManagedDomainRecovery replays only durable pending generations left by an
// interrupted API. It does not create intent or retry failed operations. The
// root worker independently checks the generation, account and route journal.
func (m *Manager) RunManagedDomainRecovery(ctx context.Context, logger *log.Logger) {
	ticker := time.NewTicker(30 * time.Second)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			m.recoverManagedDomain(ctx, logger)
		}
	}
}

func (m *Manager) recoverManagedDomain(ctx context.Context, logger *log.Logger) {
	if ctx.Err() != nil {
		return
	}
	// Do not race foreground requests or start a recovery during provisioning
	// when the account socket or shared hosting lock is absent.
	select {
	case m.siteSlots <- struct{}{}:
		defer func() { <-m.siteSlots }()
	default:
		return
	}
	info, err := os.Lstat(accountWorkerSocket)
	if err != nil || info.Mode()&os.ModeSocket == 0 {
		return
	}
	lock, err := lockHostingTransfer("/run/lock/bluecloude-preview-sites.lock")
	if err != nil {
		return
	}
	if _, err = os.Lstat(filepath.Join(previewDocumentRoot, ".root-batch-pending")); !errors.Is(err, os.ErrNotExist) {
		lock.Close()
		return
	}
	claimCtx, cancel := context.WithTimeout(ctx, 4*time.Second)
	v, found, err := m.store.ClaimStaleManagedDomain(claimCtx, time.Now())
	cancel()
	lock.Close() // The privileged helper acquires the same lock.
	if err != nil {
		if ctx.Err() == nil {
			logger.Print("managed domain recovery: could not claim pending operation")
		}
		return
	}
	if !found || ctx.Err() != nil {
		return
	}
	workCtx, stop := context.WithTimeout(ctx, 108*time.Second)
	workerErr := callManagedDomainWorker(workCtx, v.UserID, v.Domain, v.Generation)
	stop()
	// On shutdown the root worker may still be completing the request; keep
	// the durable intent pending, rather than certifying an unknown outcome.
	if ctx.Err() != nil {
		return
	}
	finishCtx, finish := context.WithTimeout(ctx, 4*time.Second)
	defer finish()
	if err = m.store.FinishManagedDomain(finishCtx, v, workerErr == nil, time.Now()); err != nil {
		if ctx.Err() == nil {
			logger.Print("managed domain recovery: could not record worker result")
		}
		return
	}
	if workerErr != nil {
		logger.Printf("managed domain recovery: generation %d for %s failed; explicit retry required", v.Generation, v.Domain)
	} else {
		logger.Printf("managed domain recovery: generation %d for %s verified", v.Generation, v.Domain)
	}
}
