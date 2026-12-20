package main

import (
	"context"
	"errors"
	"net"

	"github.com/jackc/pgx/v5"
	"google.golang.org/grpc"
	"google.golang.org/grpc/codes"
	"google.golang.org/grpc/reflection"
	"google.golang.org/grpc/status"

	"northgate.test/inventory/stockpb"
)

type stockService struct {
	stockpb.UnimplementedStockServer
	srv *server
}

func toProto(l stockLevel) *stockpb.StockLevel {
	return &stockpb.StockLevel{Sku: l.SKU, Name: l.Name, Stock: l.Stock, ReorderThreshold: l.ReorderThreshold, Status: l.Status}
}

func (s *stockService) Lookup(ctx context.Context, req *stockpb.LookupRequest) (*stockpb.StockLevel, error) {
	lvl, err := s.srv.lookupStock(ctx, req.GetSku())
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, status.Error(codes.NotFound, "unknown sku")
	}
	if err != nil {
		return nil, status.Error(codes.Unavailable, "could not read stock")
	}
	return toProto(*lvl), nil
}

func (s *stockService) LowStock(ctx context.Context, req *stockpb.LowStockRequest) (*stockpb.LowStockReply, error) {
	levels, err := s.srv.lowStock(ctx, req.GetLimit())
	if err != nil {
		return nil, status.Error(codes.Unavailable, "could not read stock")
	}
	out := &stockpb.LowStockReply{}
	for _, l := range levels {
		out.Items = append(out.Items, toProto(l))
	}
	return out, nil
}

func serveGRPC(addr string, srv *server) error {
	lis, err := net.Listen("tcp", addr)
	if err != nil {
		return err
	}
	g := grpc.NewServer()
	stockpb.RegisterStockServer(g, &stockService{srv: srv})
	reflection.Register(g)
	return g.Serve(lis)
}
