package pool

import (
	"path/filepath"
	"testing"
	"time"

	"workbuddy2api/internal/auth"
)

// 冷号轮休：当班一天（当天剩余时间仍可用），从次日 00:00 起连休 coldDays 个自然日。
func TestColdRotationDutyLifecycle(t *testing.T) {
	p := New("")
	p.SetColdRotation(2)
	p.Add(&auth.Auth{UID: "a"})
	p.Add(&auth.Auth{UID: "b"})

	now := time.Date(2026, 12, 31, 10, 30, 0, 0, time.Local)
	e := p.byUID["a"]
	p.assignColdDutyLocked(e, now)

	if e.coldDutyDay != "2026-12-31" {
		t.Fatalf("coldDutyDay=%q want 2026-12-31", e.coldDutyDay)
	}
	wantUntil := time.Date(2027, 1, 3, 0, 0, 0, 0, time.Local) // 12-31 当班 → 休 1/1、1/2 → 1/3 00:00 解冷
	if !e.coldUntil.Equal(wantUntil) {
		t.Fatalf("coldUntil=%v want %v", e.coldUntil, wantUntil)
	}
	if !e.dutyToday(now) || e.coldActive(now) || !e.healthy(now) {
		t.Fatalf("当班日当天应可用：duty=%v cold=%v healthy=%v", e.dutyToday(now), e.coldActive(now), e.healthy(now))
	}
	nextDay := time.Date(2027, 1, 1, 0, 0, 0, 0, time.Local)
	if !e.coldActive(nextDay) || e.dutyToday(nextDay) || e.healthy(nextDay) {
		t.Fatalf("次日 00:00 起应进入冷号：cold=%v duty=%v healthy=%v", e.coldActive(nextDay), e.dutyToday(nextDay), e.healthy(nextDay))
	}
	if !e.coldActive(wantUntil.Add(-time.Second)) || e.coldActive(wantUntil) {
		t.Fatalf("coldActive 边界错误：until-1s 应为冷号，until 时刻应解冷")
	}
}

func TestColdRotationPickKeepsDutyAndFallsBack(t *testing.T) {
	withNoPickGap(t)
	p := New("")
	p.SetColdRotation(2)
	p.Add(&auth.Auth{UID: "a"})
	p.Add(&auth.Auth{UID: "b"})
	p.SetCredits("a", 1)
	p.SetCredits("b", 10000) // 没有轮休时 b 权重远高于 a

	now := time.Now()
	p.assignColdDutyLocked(p.byUID["a"], now)
	for i := 0; i < 5; i++ {
		if got := p.Pick(""); got == nil || got.UID != "a" {
			t.Fatalf("iter %d: 当班号应独占当天流量，got %+v", i, got)
		}
	}

	// 当班号故障冷却 → 暖号 standby 接班；成功后接班人成为新的当班号，旧当班号立刻冷号。
	p.Cooldown("a", CoolSoft, time.Hour, "test")
	if got := p.Pick(""); got == nil || got.UID != "b" {
		t.Fatalf("当班号不可用时应由暖号接班，got %+v", got)
	}
	if !p.byUID["b"].dutyToday(time.Now()) {
		t.Fatalf("接班人被选中后应成为今日当班号")
	}
	if !p.byUID["a"].coldActive(time.Now()) {
		t.Fatalf("旧当班号被替换后应立刻进入冷号期")
	}
	if got := p.Pick(""); got == nil || got.UID != "b" {
		t.Fatalf("接班后应只选新当班号 b，got %+v", got)
	}
}

func TestColdRotationStickyCannotBypassDuty(t *testing.T) {
	p := New("")
	p.SetColdRotation(2)
	p.Add(&auth.Auth{UID: "a"})
	p.Add(&auth.Auth{UID: "b"})
	now := time.Now()
	p.assignColdDutyLocked(p.byUID["a"], now)
	if got := p.PickByUIDForModel("b", ""); got != nil {
		t.Fatalf("已有当班号 a 时，暖号 b 的旧粘性绑定不应被允许，got %+v", got)
	}
	if got := p.PickByUIDForModel("a", ""); got == nil || got.UID != "a" {
		t.Fatalf("当班号 a 的粘性命中应正常，got %+v", got)
	}
}

// 并发溢出：当班号健康但在途名额占满时，暖号可临时分流，但不得被登记为当班号，
// 更不能把原当班号清退成冷号；名额释放后请求应回到当班号。
func TestColdRotationOverflowDoesNotSwitchDuty(t *testing.T) {
	withNoPickGap(t)
	p := New("")
	p.SetColdRotation(2)
	p.Add(&auth.Auth{UID: "a"})
	p.Add(&auth.Auth{UID: "b"})
	p.SetMaxInFlight(1)
	p.assignColdDutyLocked(p.byUID["a"], time.Now())
	if !p.Acquire("a") {
		t.Fatalf("Acquire a failed")
	}
	got := p.Pick("")
	if got == nil || got.UID != "b" {
		t.Fatalf("当班号在途占满时应由暖号 b 临时分流，got %+v", got)
	}
	if p.byUID["b"].coldDutyDay != "" || p.byUID["b"].dutyToday(time.Now()) {
		t.Fatalf("溢出的暖号不应被登记为当班号：%+v", p.byUID["b"])
	}
	if !p.byUID["a"].dutyToday(time.Now()) || p.byUID["a"].coldActive(time.Now()) {
		t.Fatalf("原当班号 a 应保持当班且不冷")
	}
	p.Release("a")
	if got := p.Pick(""); got == nil || got.UID != "a" {
		t.Fatalf("名额释放后应回到当班号 a，got %+v", got)
	}
}

func TestColdRotationAllColdReturnsNilWithoutFallback(t *testing.T) {
	withNoPickGap(t)
	p := New("")
	p.SetColdRotation(2)
	p.Add(&auth.Auth{UID: "a"})
	p.Add(&auth.Auth{UID: "b"})
	yesterday := localDayKey(time.Now().AddDate(0, 0, -1))
	for _, uid := range []string{"a", "b"} {
		p.byUID[uid].coldUntil = time.Now().Add(24 * time.Hour)
		p.byUID[uid].coldDutyDay = yesterday
	}
	if got := p.Pick(""); got != nil {
		t.Fatalf("全部冷号时应返回 nil（冷号不参与全冷却兜底），got %+v", got)
	}
	if n, _ := p.ColdSummary(); n != 2 {
		t.Fatalf("ColdSummary=%d want 2", n)
	}
	st, ok := p.Status("a")
	if !ok || st.Cold != true || st.ColdUntil == nil || st.ColdUntil.IsZero() || st.DutyToday {
		t.Fatalf("status 未正确透出冷号：%+v", st)
	}
}

func TestColdRotationPersistenceAndDisable(t *testing.T) {
	dir := t.TempDir()
	fp := filepath.Join(dir, "state.json")
	p := New(fp)
	p.SetColdRotation(3)
	p.Add(&auth.Auth{UID: "a"})
	now := time.Now()
	p.assignColdDutyLocked(p.byUID["a"], now)
	wantUntil := p.byUID["a"].coldUntil
	p.Flush()
	p.Close()

	p2 := New(fp)
	p2.SyncToDir([]*auth.Auth{{UID: "a"}, {UID: "b"}})
	p2.SetColdRotation(3)
	e := p2.byUID["a"]
	if e == nil || e.coldDutyDay != localDayKey(now) || !e.coldUntil.Equal(wantUntil) {
		t.Fatalf("冷号状态重启后未恢复：%+v", e)
	}
	if !e.dutyToday(now) || e.coldActive(now) {
		t.Fatalf("重启后当班当天仍应可用")
	}

	// 关闭冷号轮休：清理状态，账号立即恢复普通选号。
	p2.SetColdRotation(0)
	if e.coldActive(now) || !e.coldUntil.IsZero() || e.coldDutyDay != "" || !e.healthy(now) {
		t.Fatalf("关闭冷号轮休后应清空冷号状态并恢复健康")
	}
	p2.Close()
}
