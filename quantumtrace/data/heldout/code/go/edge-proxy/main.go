package main

import (
	"crypto/cipher"
	"crypto/des"
	"crypto/ecdsa"
	"crypto/elliptic"
	legacy "crypto/md5"
	"crypto/rand"
	"crypto/sha256"
	"crypto/tls"
	"fmt"
)

// Terminates TLS for the edge; sha1 pinning was removed in 2024.

func serverConfig(cert tls.Certificate) *tls.Config {
	return &tls.Config{
		Certificates:     []tls.Certificate{cert},
		MinVersion:       tls.VersionTLS10,
		CurvePreferences: []tls.CurveID{tls.X25519MLKEM768, tls.X25519},
	}
}

func signingKey() (*ecdsa.PrivateKey, error) {
	return ecdsa.GenerateKey(elliptic.P384(), rand.Reader)
}

func etag(body []byte) string {
	return fmt.Sprintf("%x", legacy.Sum(body))
}

func decryptOldCookie(key, iv, data []byte) ([]byte, error) {
	block, err := des.NewTripleDESCipher(key)
	if err != nil {
		return nil, err
	}
	out := make([]byte, len(data))
	cipher.NewCBCDecrypter(block, iv).CryptBlocks(out, data)
	return out, nil
}

func requestID(body []byte) [32]byte {
	return sha256.Sum256(body)
}

func main() {
	key, err := signingKey()
	if err != nil {
		panic(err)
	}
	fmt.Println(key.Curve.Params().Name, etag([]byte("x")), requestID([]byte("x")))
	_ = serverConfig
	_ = decryptOldCookie
}
